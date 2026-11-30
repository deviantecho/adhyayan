"""Materialize the authored diagnostic questions with exact corpus section labels.

No retrieval results are used to choose the labels. This is a development set,
not an independently annotated or held-out student benchmark.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# subject | chapter | unique section substring | question
SPEC = """
science|1|Balanced Chemical|Why must the number of atoms stay equal on both sides of a reaction?
science|1|Decomposition Reaction|What type of reaction breaks one compound into simpler substances?
science|2|Acids and Bases React with Metals|Which gas is released when dilute acid reacts with a metal?
science|2|Acids and Bases React with each other|What happens when an acid and a base neutralise one another?
science|3|The Reactivity Series|How can we predict whether one metal displaces another from its salt solution?
science|3|Metals react with Water|Why do different metals behave differently when placed in water?
science|4|Homologous Series|Why do members of a family of organic compounds have similar chemical properties?
science|4|COVALENT BOND|Why does carbon share electrons instead of forming ions?
science|5|Autotrophic Nutrition|How do green plants manufacture their own food using sunlight?
science|5|Transportation in Human Beings|Why is double circulation useful in the human heart?
science|6|Reflex Actions|Why does a hand pull away from a hot object before we consciously decide to move it?
science|6|Movement Due to Growth|How do growing plant shoots bend towards light?
science|7|Budding|How does a small outgrowth on yeast develop into a new organism?
science|7|Vegetative Propagation|How can a new plant grow from a stem cutting without seeds?
science|8|Inherited Traits|What does it mean for a trait to be inherited from parents?
science|8|Sex Determination|How do sex chromosomes determine whether a human child is male or female?
science|9|Refraction through a Rectangular Glass Slab|Why does a ray shift sideways after passing through a glass slab?
science|9|Mirror Formula and Magnification|How are object distance, image distance and focal length related for a spherical mirror?
science|10|Power of Accommodation|How does the eye adjust to see both nearby and distant objects clearly?
science|10|Tyndall Effect|Why does a beam of light become visible in a colloidal mixture?
science|11|OHM|How does the current through a conductor change with potential difference at constant temperature?
science|11|Resistors in Parallel|Why does connecting resistors in parallel reduce their equivalent resistance?
science|12|Right-Hand Thumb Rule|How can I determine the direction of the magnetic field around a straight wire carrying current?
science|12|Current in a Solenoid|Why does a coil carrying current behave like a bar magnet?
science|13|Food Chains and Webs|How does energy pass between trophic levels in an ecosystem?
science|13|Ozone Layer|Why is stratospheric ozone important for living organisms?
mathematics|1|Fundamental Theorem|Why is the prime factorisation of a composite number unique?
mathematics|1|Revisiting Irrational|How can we prove that the square root of two is irrational?
mathematics|2|Geometrical Meaning|What do the intersections of a polynomial graph with the x-axis represent?
mathematics|2|Relationship between Zeroes|How are the sum and product of the zeroes related to the coefficients of a quadratic polynomial?
mathematics|3|Graphical Method|What does it mean if the graphs of two linear equations are parallel?
mathematics|3|Elimination Method|How can I cancel one variable when solving two linear equations?
mathematics|4|Factorisation|How do we solve a quadratic equation by splitting it into two factors?
mathematics|4|Nature of Roots|How does the discriminant tell us the number of real roots?
mathematics|5|5.2 Arithmetic|How do I recognise a sequence in which consecutive terms differ by a constant?
mathematics|5|Sum of First|How can I add the first n terms of an arithmetic progression without listing them all?
mathematics|6|Similar Figures|What is the difference between two figures having the same shape and having the same size?
mathematics|6|Criteria for Similarity|Which angle and side conditions establish that two triangles are similar?
mathematics|7|Distance Formula|How can I calculate the length between two points from their Cartesian coordinates?
mathematics|7|Section Formula|How do I find the coordinates of a point dividing a line segment in a given ratio?
mathematics|8|Trigonometric Ratios of Some|What are the sine and cosine values for thirty and sixty degrees?
mathematics|8|Trigonometric Identities|Why is the sum of squared sine and squared cosine equal to one?
mathematics|9|Heights and Distances|How can the angle of elevation and horizontal distance be used to find a tower's height?
mathematics|9|Heights and Distances|How does an angle of depression help find the distance of a boat from a cliff?
mathematics|10|Tangent to a Circle|What is the angle between a tangent and the radius at its point of contact?
mathematics|10|Number of Tangents|Why are the two tangent lengths from an external point equal?
mathematics|11|Areas of Sector|How do we calculate the area of a sector from its angle and radius?
mathematics|11|Areas of Sector|How is the area of a circular segment found using a sector and a triangle?
mathematics|12|Surface Area of a Combination|How do we find the exposed surface area when a hemisphere is joined to a cylinder?
mathematics|12|Volume of a Combination|How can the volume of an object made from a cone and a cylinder be calculated?
mathematics|13|Mean of Grouped|How is the mean calculated from class intervals and their frequencies?
mathematics|13|Median of Grouped|How do we identify the median class in a grouped frequency table?
mathematics|14|Theoretical Approach|How do favourable outcomes and total equally likely outcomes determine probability?
mathematics|14|Theoretical Approach|Why do the probabilities of an event and its complement add up to one?
""".strip()

OOD = [
    ("far", "What is the weather forecast for Delhi tomorrow?"),
    ("far", "Who won yesterday's cricket match?"),
    ("far", "Write a Python script to deploy Kubernetes containers."),
    ("far", "Recommend a restaurant for dinner in Mumbai."),
    ("far", "What is the current exchange rate of the dollar?"),
    ("far", "Which smartphone should I buy this month?"),
    ("near", "Derive the time-dependent Schrodinger equation for a quantum particle."),
    ("near", "Explain the mechanism of CRISPR Cas9 genome editing."),
    ("near", "Calculate the derivative of sin x using calculus."),
    ("near", "Evaluate the definite integral of x squared between zero and one."),
    ("near", "Explain general relativity using Einstein's field equations."),
    ("near", "Describe the SN1 reaction mechanism and carbocation rearrangement."),
]


def main():
    chunks = json.loads((ROOT / "data/chunk_metadata.json").read_text(encoding="utf-8"))
    cases = []
    for n, line in enumerate(SPEC.splitlines(), 1):
        subject, chapter, match, question = line.split("|", 3)
        sections = sorted({c["section"] for c in chunks if c["subject"] == subject
                           and c["chapter_file"] == f"chapter{chapter}" and match in c["section"]})
        if len(sections) != 1:
            raise ValueError((line, sections))
        cases.append(dict(id=f"in-{n:02d}", kind="in_domain", question=question,
                          subject=subject.title(), gold_sections=[dict(subject=subject,
                          chapter_file=f"chapter{chapter}", section=sections[0])]))
    for n, (distance, question) in enumerate(OOD, 1):
        cases.append(dict(id=f"out-{n:02d}", kind="out_of_domain", difficulty=distance,
                          question=question, subject="All Subjects", gold_sections=[]))
    payload = dict(version=1, provenance="AI-authored corpus-informed development diagnostic; not held out or human validated",
                   relevance_unit="reference section (not exhaustive chunk relevance)", cases=cases)
    (ROOT / "evaluation/questions.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    print(f"Wrote {len(cases)} cases")


if __name__ == "__main__":
    main()
