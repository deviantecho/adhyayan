"""Bounded evaluation calls with provider usage, explicit routing and audit logs."""
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter,sleep,monotonic

from dotenv import load_dotenv
from google import genai
from google.genai import types
from openai import OpenAI
import math
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]


class QuotaBlockedError(RuntimeError):
    """No more API calls in this run after a quota response."""


class ProviderAccessBlockedError(RuntimeError):
    """No more API calls after a provider authentication/access rejection."""


def estimate_cost(usage, model, pricing, today=None):
    today=today or date.today().isoformat()
    if today < pricing['checked_on'] or today > pricing['valid_through']:
        return None, 'pricing_snapshot_out_of_date'
    rates=pricing['models'].get(model)
    if not rates:
        return None, 'reported_model_not_priced'
    if usage is None or usage.get('prompt_token_count') is None or usage.get('candidates_token_count') is None:
        return None, 'usage_unavailable'
    prompt=usage['prompt_token_count']
    cached=usage.get('cached_content_token_count') or 0
    output=usage['candidates_token_count']+(usage.get('thoughts_token_count') or 0)
    if prompt<0 or cached<0 or cached>prompt or output<0 or usage.get('tool_use_prompt_token_count'):
        return None, 'usage_not_supported'
    return ((prompt-cached)*rates['input_per_million']+cached*rates['cached_input_per_million']+
            output*rates['output_per_million'])/1_000_000, 'estimated_standard_text_rates'


class MeasuredGemini:
    provider='gemini'
    settings_description='temperature 0; thinking off; generation capped at 1024 tokens; judge 4096'
    def __init__(self, output, model='gemini-2.5-flash', max_calls=40, pricing_path=None):
        load_dotenv(ROOT/'.env')
        self.client=genai.Client(api_key=os.environ['GEMINI_API_KEY'],http_options=types.HttpOptions(
            timeout=30000,retry_options=types.HttpRetryOptions(attempts=1)))
        self.model=model
        self.output=Path(output)
        self.max_calls=max_calls
        self.records=[]
        self.phase='generation'
        self.case_id=''
        self.min_interval=float(os.getenv('EVAL_MIN_INTERVAL_SECONDS','8'))
        if self.min_interval<0:raise ValueError('EVAL_MIN_INTERVAL_SECONDS must be nonnegative')
        self.last_started=None
        self.quota_blocked=False
        self.pricing_path=Path(pricing_path or ROOT/'evaluation/pricing.json')
        self.pricing=json.loads(self.pricing_path.read_text())

    def complete(self,prompt,schema=None,max_output_tokens=1024):
        if self.quota_blocked:
            raise QuotaBlockedError('Provider quota was exhausted; start a new run after quota is available')
        if len(self.records)>=self.max_calls:
            raise RuntimeError('Evaluation call budget exhausted')
        if self.last_started is not None:
            sleep(max(0,self.min_interval-(monotonic()-self.last_started)))
        self.last_started=monotonic()
        config=dict(temperature=0,max_output_tokens=max_output_tokens,
                    thinking_config=types.ThinkingConfig(thinking_budget=0))
        if schema:
            config.update(response_mime_type='application/json',response_schema=schema)
        start=perf_counter()
        record=dict(case_id=self.case_id,phase=self.phase,requested_model=self.model,
                    prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                    prompt=prompt,created_utc=datetime.now(timezone.utc).isoformat(),
                    settings=dict(temperature=0,max_output_tokens=max_output_tokens,thinking_budget=0,
                                  min_interval_seconds=self.min_interval),
                    status='error',usage=None,estimated_cost_usd=None)
        try:
            response=self.client.models.generate_content(model=self.model,contents=prompt,
                        config=types.GenerateContentConfig(**config))
            usage=response.usage_metadata.model_dump() if response.usage_metadata else None
            actual_model=response.model_version
            cost,basis=estimate_cost(usage,actual_model,self.pricing)
            record.update(reported_model=actual_model,usage=usage,estimated_cost_usd=cost,cost_basis=basis,
                          text=response.text or '',finish_reason=str(response.candidates[0].finish_reason)
                          if response.candidates else None)
            if not response.text:
                raise ValueError('Provider returned no text')
            if not response.candidates or str(response.candidates[0].finish_reason).split('.')[-1] != 'STOP':
                raise ValueError('Provider response was not a normal completed generation')
            record['status']='ok'
            return response.text
        except Exception as error:
            record.update(error_type=type(error).__name__,error_code=getattr(error,'code',None))
            def quota_fields(value):
                found=[]
                if isinstance(value,dict):
                    found.extend({k:v} for k,v in value.items() if k in {'quotaMetric','quotaId','retryDelay'})
                    for child in value.values():found.extend(quota_fields(child))
                elif isinstance(value,list):
                    for child in value:found.extend(quota_fields(child))
                return found
            record['quota_details']=quota_fields(getattr(error,'details',{}))
            if record['error_code']==429:self.quota_blocked=True
            raise
        finally:
            record['latency_ms']=(perf_counter()-start)*1000
            self.records.append(record)
            with (self.output/'calls.jsonl').open('a',encoding='utf-8') as f:
                f.write(json.dumps(record,ensure_ascii=False)+'\n')

    def generate(self,prompt):
        return self.complete(prompt)

    def summary(self):
        priced=[r for r in self.records if r.get('estimated_cost_usd') is not None]
        total=sum(r['estimated_cost_usd'] for r in priced)
        return dict(attempts=len(self.records),successes=sum(r['status']=='ok' for r in self.records),
                    priced_calls=len(priced),total_estimated_cost_usd=total if len(priced)==len(self.records) else None,
                    known_estimated_cost_usd=total,
                    prompt_tokens=sum((r.get('usage') or {}).get('prompt_token_count') or 0 for r in self.records),
                    output_tokens=sum(((r.get('usage') or {}).get('candidates_token_count') or 0)+
                        ((r.get('usage') or {}).get('thoughts_token_count') or 0) for r in self.records),
                    reported_models=sorted({r['reported_model'] for r in self.records if r.get('reported_model')}),
                    pricing_sha256=hashlib.sha256(self.pricing_path.read_bytes()).hexdigest(),
                    note='Known token/cost totals exclude unreported usage on failed calls. Standard-rate estimate; actual billing/free tier not verified.')


class MeasuredOmniRoute(MeasuredGemini):
    """Record local or explicitly configured HTTPS gateways without inventing prices."""
    provider='omniroute'
    settings_description='temperature 0 requested; generation capped at 1024 tokens; judge 4096; upstream settings may be translated by gateway'

    def __init__(self,output,model=None,max_calls=40,provider='omniroute'):
        load_dotenv(ROOT/'.env')
        self.provider=provider
        if provider=='openai-compatible':load_dotenv(ROOT/'evaluation-provider.env')
        self.model=model or os.environ.get('EVAL_MODEL' if provider=='openai-compatible' else 'OMNIROUTE_MODEL')
        if not self.model:raise ValueError('Specify --model or the provider model environment variable')
        base_url=os.environ['EVAL_BASE_URL'] if provider=='openai-compatible' else os.getenv('OMNIROUTE_BASE_URL','http://127.0.0.1:20128/v1')
        parsed=urlsplit(base_url)
        if provider=='omniroute' and parsed.hostname not in {'localhost','127.0.0.1','::1'}:
            raise ValueError('Local evaluation requires a loopback OMNIROUTE_BASE_URL')
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Put credentials in the API key variable, not the base URL')
        if provider=='openai-compatible' and parsed.scheme!='https':raise ValueError('Remote provider requires HTTPS')
        self.endpoint=base_url.rstrip('/')
        self.request_options={}
        reasoning=os.getenv('EVAL_REASONING_ENABLED')
        if reasoning is not None:
            if parsed.hostname!='openrouter.ai' or reasoning.lower() not in {'true','false'}:
                raise ValueError('EVAL_REASONING_ENABLED requires OpenRouter and true or false')
            self.request_options={'extra_body':{'reasoning':{'enabled':reasoning.lower()=='true'}}}
        timeout=float(os.getenv('EVAL_TIMEOUT_SECONDS','120'))
        self.min_interval=float(os.getenv('EVAL_MIN_INTERVAL_SECONDS','1'))
        if not math.isfinite(timeout) or timeout<=0 or not math.isfinite(self.min_interval) or self.min_interval<0:
            raise ValueError('Evaluation timeout and pacing must be finite; timeout positive and pacing nonnegative')
        api_key=os.environ['EVAL_API_KEY'] if provider=='openai-compatible' else os.getenv('OMNIROUTE_API_KEY') or 'not-needed'
        self.client=OpenAI(base_url=base_url,api_key=api_key,timeout=timeout,max_retries=0)
        self.output=Path(output);self.max_calls=max_calls;self.records=[]
        self.phase='generation';self.case_id='';self.last_started=None;self.quota_blocked=False
        self.access_blocked=False
        self.pricing_path=ROOT/'evaluation/pricing.json'

    def complete(self,prompt,schema=None,max_output_tokens=1024):
        if self.access_blocked:raise ProviderAccessBlockedError('Gateway rejected API access; further calls stopped')
        if self.quota_blocked:raise QuotaBlockedError('Gateway returned quota exhaustion; further calls stopped')
        if len(self.records)>=self.max_calls:raise RuntimeError('Evaluation call budget exhausted')
        if self.last_started is not None:sleep(max(0,self.min_interval-(monotonic()-self.last_started)))
        self.last_started=monotonic()
        # Schema travels in the prompt for gateways that do not support response_format.
        sent_prompt=prompt
        if schema:
            sent_prompt+='\nReturn ONLY one JSON object matching this schema. No markdown fences or commentary:\n'+json.dumps(schema.model_json_schema())
        record=dict(case_id=self.case_id,phase=self.phase,provider=self.provider,endpoint=self.endpoint,
                    requested_model=self.model,prompt=sent_prompt,prompt_sha256=hashlib.sha256(sent_prompt.encode()).hexdigest(),
                    created_utc=datetime.now(timezone.utc).isoformat(),status='error',usage=None,
                    estimated_cost_usd=None,cost_basis='gateway_pricing_unverified',
                    settings=dict(temperature=0,max_output_tokens=max_output_tokens,min_interval_seconds=self.min_interval,
                                  request_options=self.request_options,
                                  schema_mode='prompt' if schema else None),
                    model_identity_note='Requested route and gateway-reported model; upstream identity is not independently attested')
        start=perf_counter()
        try:
            response=self.client.chat.completions.create(model=self.model,messages=[dict(role='user',content=sent_prompt)],
                                                        temperature=0,max_tokens=max_output_tokens,**self.request_options)
            usage=response.usage.model_dump() if response.usage else None
            normalized_usage=None if usage is None else dict(prompt_token_count=usage.get('prompt_tokens'),
                candidates_token_count=usage.get('completion_tokens'),thoughts_token_count=0,
                cached_content_token_count=(usage.get('prompt_tokens_details') or {}).get('cached_tokens'))
            choice=response.choices[0] if response.choices else None
            text=choice.message.content if choice else None
            record.update(reported_model=response.model,raw_usage=usage,usage=normalized_usage,text=text or '',
                          finish_reason=choice.finish_reason if choice else None)
            reported_cost=(usage or {}).get('cost')
            if urlsplit(self.endpoint).hostname=='openrouter.ai' and type(reported_cost) in {int,float} and math.isfinite(reported_cost) and reported_cost>=0:
                record['provider_reported_cost_usd']=reported_cost
            if not text or not choice or choice.finish_reason!='stop':raise ValueError('Missing or incomplete gateway completion')
            record['status']='ok'
            return text
        except Exception as error:
            code=getattr(error,'status_code',None)
            record.update(error_type=type(error).__name__,error_code=code)
            if code==429:self.quota_blocked=True
            if code in {401,403}:self.access_blocked=True
            raise
        finally:
            record['latency_ms']=(perf_counter()-start)*1000
            self.records.append(record)
            with (self.output/'calls.jsonl').open('a',encoding='utf-8') as file:
                file.write(json.dumps(record,ensure_ascii=False)+'\n')

    def summary(self):
        result=super().summary()
        result.update(provider=self.provider,requested_model=self.model,endpoint=self.endpoint,
                      total_estimated_cost_usd=None,known_estimated_cost_usd=None,pricing_sha256=None,
                      usage_reported_calls=sum(r.get('usage') is not None for r in self.records),
                      note='Gateway-reported token counts and model IDs; upstream identity/settings not independently attested. Gateway billing is unverified, so cost is unknown, not zero. Completion tokens already include any reported reasoning tokens.')
        costs=[r['provider_reported_cost_usd'] for r in self.records if 'provider_reported_cost_usd' in r]
        result.update(provider_reported_cost_calls=len(costs),
                      provider_reported_cost_usd=sum(costs) if costs and len(costs)==len(self.records) else None,
                      known_provider_reported_cost_usd=sum(costs) if costs else None)
        return result


def measured_client(output,provider=None,model=None,max_calls=40):
    load_dotenv(ROOT/'.env')
    provider=provider or os.getenv('LLM_PROVIDER','gemini').lower()
    if provider in {'omniroute','openai-compatible'}:return MeasuredOmniRoute(output,model,max_calls,provider)
    if provider=='gemini':return MeasuredGemini(output,model or os.getenv('GEMINI_MODEL','gemini-2.5-flash'),max_calls)
    raise ValueError('Unknown evaluation provider')
