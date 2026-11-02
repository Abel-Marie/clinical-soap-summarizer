"""The simulator's "world": conditions, presentations, and the drugs patients take.

This catalog is deliberately separate from the system's drug knowledge base in
``normalize/``. The simulator plays the role of reality; the extractor and checklist must
recognise what is said using their own lexicon, so gaps between the two show up as measurable
errors instead of being hidden by shared code.

RxCUIs are ingredient-level RxNorm concept IDs included for illustration. They were not
verified against a live RxNav service in this offline build.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DrugSpec:
    generic: str
    rxcui: str
    brands: tuple[str, ...]
    strengths: tuple[float, ...]
    unit: str
    frequency: str  # QD, BID, TID, QID, QHS, PRN
    route: str = "PO"
    classes: tuple[str, ...] = ()


def _d(
    generic: str,
    rxcui: str,
    brands: tuple[str, ...],
    strengths: tuple[float, ...],
    unit: str,
    frequency: str,
    route: str = "PO",
    classes: tuple[str, ...] = (),
) -> DrugSpec:
    return DrugSpec(generic, rxcui, brands, strengths, unit, frequency, route, classes)


DRUGS: dict[str, DrugSpec] = {
    d.generic: d
    for d in [
        # cardiovascular
        _d(
            "lisinopril",
            "29046",
            ("Zestril", "Prinivil"),
            (10, 20, 40),
            "mg",
            "QD",
            classes=("ace_inhibitor",),
        ),
        _d("amlodipine", "17767", ("Norvasc",), (5, 10), "mg", "QD"),
        _d("losartan", "52175", ("Cozaar",), (25, 50, 100), "mg", "QD"),
        _d(
            "hydrochlorothiazide",
            "5487",
            (),
            (12.5, 25),
            "mg",
            "QD",
            classes=("sulfonamide_nonantibiotic",),
        ),
        _d("metoprolol", "6918", ("Toprol XL", "Lopressor"), (25, 50, 100), "mg", "QD"),
        _d("atorvastatin", "83367", ("Lipitor",), (20, 40, 80), "mg", "QHS", classes=("statin",)),
        _d("simvastatin", "36567", ("Zocor",), (20, 40), "mg", "QHS", classes=("statin",)),
        _d("rosuvastatin", "301542", ("Crestor",), (10, 20), "mg", "QD", classes=("statin",)),
        _d("aspirin", "1191", (), (81,), "mg", "QD", classes=("nsaid",)),
        _d("clopidogrel", "32968", ("Plavix",), (75,), "mg", "QD"),
        _d("apixaban", "1364430", ("Eliquis",), (2.5, 5), "mg", "BID"),
        _d("warfarin", "11289", ("Coumadin",), (2.5, 5), "mg", "QD"),
        _d("furosemide", "4603", ("Lasix",), (20, 40), "mg", "QD"),
        _d("carvedilol", "20352", ("Coreg",), (6.25, 12.5, 25), "mg", "BID"),
        _d("spironolactone", "9997", ("Aldactone",), (25, 50), "mg", "QD"),
        # endocrine
        _d("metformin", "6809", ("Glucophage",), (500, 1000), "mg", "BID"),
        _d("glipizide", "4821", ("Glucotrol",), (5, 10), "mg", "QD", classes=("sulfonylurea",)),
        _d("sitagliptin", "593411", ("Januvia",), (50, 100), "mg", "QD"),
        _d("insulin glargine", "274783", ("Lantus",), (10, 20, 24), "units", "QHS", route="SC"),
        _d("levothyroxine", "10582", ("Synthroid",), (50, 75, 88, 100, 112), "mcg", "QD"),
        # respiratory / allergy
        _d("montelukast", "88249", ("Singulair",), (10,), "mg", "QHS"),
        _d("fluticasone", "41126", ("Flovent",), (110, 220), "mcg", "BID", route="INH"),
        _d("cetirizine", "20610", ("Zyrtec",), (10,), "mg", "QD"),
        _d("loratadine", "28889", ("Claritin",), (10,), "mg", "QD"),
        # mental health / neuro
        _d("sertraline", "36437", ("Zoloft",), (50, 100), "mg", "QD"),
        _d("escitalopram", "321988", ("Lexapro",), (10, 20), "mg", "QD"),
        _d("bupropion", "42347", ("Wellbutrin",), (150, 300), "mg", "QD"),
        _d("trazodone", "10737", ("Desyrel",), (50, 100), "mg", "QHS"),
        _d("gabapentin", "25480", ("Neurontin",), (100, 300), "mg", "TID"),
        _d("sumatriptan", "37418", ("Imitrex",), (50, 100), "mg", "PRN"),
        # GI / GU / other
        _d("omeprazole", "7646", ("Prilosec",), (20, 40), "mg", "QD"),
        _d("pantoprazole", "40790", ("Protonix",), (40,), "mg", "QD"),
        _d("famotidine", "4278", ("Pepcid",), (20,), "mg", "BID"),
        _d("tamsulosin", "77492", ("Flomax",), (0.4,), "mg", "QHS"),
        _d("allopurinol", "519", ("Zyloprim",), (100, 300), "mg", "QD"),
        # analgesics / musculoskeletal
        _d("ibuprofen", "5640", ("Advil", "Motrin"), (400, 600), "mg", "TID", classes=("nsaid",)),
        _d("naproxen", "7258", ("Aleve", "Naprosyn"), (250, 500), "mg", "BID", classes=("nsaid",)),
        _d("meloxicam", "41493", ("Mobic",), (7.5, 15), "mg", "QD", classes=("nsaid",)),
        _d("acetaminophen", "161", ("Tylenol",), (500, 650), "mg", "TID"),
        _d("cyclobenzaprine", "21949", ("Flexeril",), (5, 10), "mg", "TID"),
        # anti-infectives
        _d("amoxicillin", "723", ("Amoxil",), (500, 875), "mg", "BID", classes=("penicillin",)),
        _d(
            "amoxicillin-clavulanate",
            "19711",
            ("Augmentin",),
            (875,),
            "mg",
            "BID",
            classes=("penicillin",),
        ),
        _d("azithromycin", "18631", ("Zithromax",), (250, 500), "mg", "QD", classes=("macrolide",)),
        _d("doxycycline", "3640", ("Vibramycin",), (100,), "mg", "BID", classes=("tetracycline",)),
        _d("cephalexin", "2231", ("Keflex",), (500,), "mg", "QID", classes=("cephalosporin",)),
        _d("nitrofurantoin", "7454", ("Macrobid",), (100,), "mg", "BID"),
        _d(
            "ciprofloxacin",
            "2551",
            ("Cipro",),
            (250, 500),
            "mg",
            "BID",
            classes=("fluoroquinolone",),
        ),
        _d(
            "sulfamethoxazole-trimethoprim",
            "10831",
            ("Bactrim",),
            (800,),
            "mg",
            "BID",
            classes=("sulfonamide_antibiotic",),
        ),
    ]
}


@dataclass(frozen=True)
class ChronicCondition:
    name: str
    spoken: str
    drugs: tuple[str, ...]
    related_findings: tuple[str, ...] = ()


CHRONIC: dict[str, ChronicCondition] = {
    c.name: c
    for c in [
        ChronicCondition(
            "hypertension",
            "blood pressure",
            ("lisinopril", "amlodipine", "losartan", "hydrochlorothiazide"),
        ),
        ChronicCondition(
            "type 2 diabetes",
            "diabetes",
            ("metformin", "glipizide", "sitagliptin", "insulin glargine"),
        ),
        ChronicCondition(
            "hyperlipidemia", "cholesterol", ("atorvastatin", "simvastatin", "rosuvastatin")
        ),
        ChronicCondition("hypothyroidism", "thyroid", ("levothyroxine",)),
        ChronicCondition("asthma", "asthma", ("montelukast", "fluticasone")),
        ChronicCondition("depression", "mood", ("sertraline", "escitalopram", "bupropion")),
        ChronicCondition("GERD", "reflux", ("omeprazole", "pantoprazole", "famotidine")),
        ChronicCondition("atrial fibrillation", "afib", ("apixaban", "metoprolol")),
        ChronicCondition(
            "heart failure", "heart failure", ("furosemide", "carvedilol", "spironolactone")
        ),
        ChronicCondition("gout", "gout", ("allopurinol",)),
        ChronicCondition("BPH", "prostate", ("tamsulosin",)),
        ChronicCondition("coronary artery disease", "heart", ("aspirin", "clopidogrel")),
        ChronicCondition("insomnia", "sleep", ("trazodone",)),
        ChronicCondition("neuropathy", "neuropathy", ("gabapentin",)),
        ChronicCondition("allergic rhinitis", "allergies", ("cetirizine", "loratadine")),
    ]
}


@dataclass(frozen=True)
class Presentation:
    """An acute reason for the visit."""

    key: str
    assessment: str
    lateral: bool
    # (concept, lateral?) positive history findings; "{site}" concepts take the laterality
    positives: tuple[tuple[str, bool], ...]
    exam_positive: tuple[tuple[str, bool], ...]
    exam_negative: tuple[str, ...]
    ros_negative_pool: tuple[str, ...]
    # candidate new prescriptions in preference order (first one not blocked by an allergy wins)
    treatments: tuple[str, ...]
    fever: bool = False
    follow_up: tuple[int, str] = (2, "weeks")
    complaint_phrases: tuple[str, ...] = field(default_factory=tuple)


PRESENTATIONS: dict[str, Presentation] = {
    p.key: p
    for p in [
        Presentation(
            "knee_oa",
            "osteoarthritis of the {lat} knee",
            True,
            (("knee pain", True), ("knee stiffness", True)),
            (("knee swelling", True), ("knee tenderness", True)),
            ("redness", "warmth"),
            ("fever", "chills", "numbness", "rash", "weakness"),
            ("meloxicam", "naproxen", "acetaminophen"),
            follow_up=(4, "weeks"),
            complaint_phrases=(
                "my {lat} knee has been, uh, really aching for about {dur}",
                "I've had pain in my {lat} knee for like {dur} now",
            ),
        ),
        Presentation(
            "shoulder_strain",
            "rotator cuff strain of the {lat} shoulder",
            True,
            (("shoulder pain", True),),
            (("shoulder tenderness", True),),
            ("swelling", "redness"),
            ("fever", "numbness", "weakness", "chest pain", "neck pain"),
            ("naproxen", "ibuprofen", "acetaminophen"),
            follow_up=(3, "weeks"),
            complaint_phrases=(
                "my {lat} shoulder hurts, um, especially when I reach up, it's been {dur}",
                "I've got this pain in my {lat} shoulder, started about {dur} ago",
            ),
        ),
        Presentation(
            "ankle_sprain",
            "sprain of the {lat} ankle",
            True,
            (("ankle swelling", True), ("ankle pain", True)),
            (("ankle swelling", True), ("ankle tenderness", True)),
            ("bruising",),
            ("numbness", "fever", "knee pain"),
            ("ibuprofen", "naproxen", "acetaminophen"),
            follow_up=(2, "weeks"),
            complaint_phrases=(
                "I rolled my {lat} ankle, uh, stepping off a curb about {dur} ago and it's still swollen",
                "my {lat} ankle is all swollen since I twisted it, so, {dur}",
            ),
        ),
        Presentation(
            "otitis",
            "acute otitis media of the {lat} ear",
            True,
            (("ear pain", True),),
            (("ear redness", True),),
            ("ear discharge",),
            ("cough", "sore throat", "dizziness", "rash", "vomiting"),
            ("amoxicillin", "azithromycin"),
            fever=True,
            follow_up=(10, "days"),
            complaint_phrases=(
                "my {lat} ear has been killing me for {dur}",
                "I've got, um, this pain in my {lat} ear, it's been {dur}",
            ),
        ),
        Presentation(
            "cellulitis",
            "cellulitis of the {lat} lower leg",
            True,
            (("leg redness", True), ("leg swelling", True)),
            (("leg redness", True), ("leg warmth", True)),
            ("drainage",),
            ("chest pain", "shortness of breath", "numbness", "vomiting"),
            ("cephalexin", "doxycycline"),
            fever=True,
            follow_up=(1, "weeks"),
            complaint_phrases=(
                "my {lat} leg got all, uh, red over the last {dur}",
                "there's this red patch on my {lat} leg, it showed up {dur} ago",
            ),
        ),
        Presentation(
            "low_back",
            "acute low back strain",
            False,
            (("back pain", False),),
            (("back tenderness", False),),
            ("leg weakness",),
            ("numbness", "fever", "weight loss", "dysuria", "leg weakness"),
            ("cyclobenzaprine", "naproxen", "acetaminophen"),
            follow_up=(3, "weeks"),
            complaint_phrases=(
                "my lower back's been really sore since I, um, moved some furniture {dur} ago",
                "I threw out my back, it's been hurting for {dur}",
            ),
        ),
        Presentation(
            "sinusitis",
            "acute bacterial sinusitis",
            False,
            (("sinus pressure", False), ("nasal congestion", False), ("headache", False)),
            (),
            ("wheezing",),
            ("chest pain", "shortness of breath", "vomiting", "rash", "neck stiffness"),
            ("amoxicillin-clavulanate", "doxycycline"),
            fever=True,
            follow_up=(10, "days"),
            complaint_phrases=(
                "I've had this, uh, sinus pressure for {dur}",
                "I've got all this sinus pressure, it's been {dur}",
            ),
        ),
        Presentation(
            "uti",
            "uncomplicated urinary tract infection",
            False,
            (("dysuria", False), ("urinary frequency", False)),
            (),
            ("back tenderness",),
            ("fever", "vomiting", "back pain", "blood in urine", "vaginal discharge"),
            ("nitrofurantoin", "sulfamethoxazole-trimethoprim", "ciprofloxacin"),
            follow_up=(1, "weeks"),
            complaint_phrases=(
                "it burns when I pee, for {dur} now",
                "I think I have a bladder infection, there's burning with urination since {dur} ago",
            ),
        ),
        Presentation(
            "allergic_rhinitis_flare",
            "seasonal allergic rhinitis",
            False,
            (("nasal congestion", False), ("sneezing", False), ("itchy eyes", False)),
            (),
            ("wheezing",),
            ("fever", "shortness of breath", "chest pain", "sore throat"),
            ("cetirizine", "loratadine"),
            follow_up=(2, "months"),
            complaint_phrases=(
                "my allergies are acting up, I've got a really stuffy nose, for {dur}",
            ),
        ),
        Presentation(
            "migraine",
            "migraine without aura",
            False,
            (("headache", False), ("nausea", False)),
            (),
            ("neck stiffness",),
            ("fever", "numbness", "weakness", "vision changes", "vomiting"),
            ("sumatriptan",),
            follow_up=(6, "weeks"),
            complaint_phrases=(
                "I keep getting these, um, really bad headaches, a few a week for {dur}",
            ),
        ),
        Presentation(
            "chronic_followup",
            "{chronic}",
            False,
            (("fatigue", False),),
            (),
            ("edema",),
            ("chest pain", "shortness of breath", "dizziness", "palpitations", "headache"),
            (),
            follow_up=(3, "months"),
            complaint_phrases=(
                "just here for my, uh, regular check-up on my {chronic_spoken}, but I've been a little tired lately",
                "I'm here for my follow-up, I've been feeling a little tired lately though",
            ),
        ),
    ]
}


@dataclass(frozen=True)
class AllergenSpec:
    substance: str
    spoken: tuple[str, ...]
    reactions: tuple[str, ...]
    blocks_classes: tuple[str, ...] = ()
    blocks_drugs: tuple[str, ...] = ()
    weight: float = 1.0


ALLERGENS: tuple[AllergenSpec, ...] = (
    AllergenSpec(
        "penicillin",
        ("penicillin", "PCN"),
        ("hives", "a rash", "swelling"),
        blocks_classes=("penicillin",),
        weight=0.30,
    ),
    AllergenSpec(
        "sulfa",
        ("sulfa", "sulfa drugs"),
        ("a rash", "hives"),
        blocks_classes=("sulfonamide_antibiotic",),
        weight=0.14,
    ),
    AllergenSpec("codeine", ("codeine",), ("nausea", "vomiting"), weight=0.08),
    AllergenSpec(
        "ibuprofen",
        ("ibuprofen", "Motrin"),
        ("swelling", "hives"),
        blocks_classes=("nsaid",),
        weight=0.07,
    ),
    AllergenSpec(
        "amoxicillin", ("amoxicillin",), ("hives",), blocks_classes=("penicillin",), weight=0.06
    ),
    AllergenSpec("latex", ("latex",), ("itching",), weight=0.05),
    AllergenSpec("peanuts", ("peanuts",), ("throat swelling",), weight=0.05),
    AllergenSpec("shellfish", ("shellfish",), ("hives",), weight=0.04),
    AllergenSpec(
        "cephalexin",
        ("cephalexin", "Keflex"),
        ("a rash",),
        blocks_classes=("cephalosporin",),
        weight=0.03,
    ),
)

FAMILY_HISTORY: tuple[tuple[str, str], ...] = (
    ("a heart attack", "myocardial infarction"),
    ("a stroke", "stroke"),
    ("diabetes", "diabetes"),
    ("colon cancer", "colon cancer"),
    ("breast cancer", "breast cancer"),
)

RELATIVES: tuple[str, ...] = ("father", "mother", "brother", "sister")

FIRST_NAMES_F = (
    "Maria",
    "Linda",
    "Grace",
    "Hannah",
    "Sofia",
    "Ruth",
    "Elena",
    "Priya",
    "Aisha",
    "Joan",
)
FIRST_NAMES_M = (
    "James",
    "Daniel",
    "Samuel",
    "Omar",
    "Victor",
    "Peter",
    "Mateo",
    "Arjun",
    "Henry",
    "Paul",
)
LAST_NAMES = (
    "Alder",
    "Brennan",
    "Castillo",
    "Dorsey",
    "Ellison",
    "Farrow",
    "Galvez",
    "Hartley",
    "Iverson",
    "Jansen",
    "Kowal",
    "Lindqvist",
    "Moreau",
    "Nakamura",
    "Okafor",
    "Pereira",
    "Quinlan",
    "Rasmussen",
)
