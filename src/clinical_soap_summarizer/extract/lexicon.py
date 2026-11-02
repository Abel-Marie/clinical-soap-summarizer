"""Clinical vocabulary for the rule-based extractor: findings, body sites, conditions,
non-drug allergens, frequencies, routes, medication actions, and ConText trigger terms."""

from __future__ import annotations

# --------------------------------------------------------------------- findings
# canonical concept -> surface phrases (matched case-insensitively on word boundaries)
FINDINGS: dict[str, tuple[str, ...]] = {
    "chest pain": ("chest pain", "chest pressure", "chest tightness"),
    "shortness of breath": (
        "shortness of breath",
        "short of breath",
        "trouble breathing",
        "difficulty breathing",
        "dyspnea",
        "sob",
    ),
    "fever": ("fever", "fevers", "febrile"),
    "chills": ("chills",),
    "cough": ("cough", "coughing"),
    "headache": ("headache", "headaches"),
    "nausea": ("nausea", "nauseous", "nauseated"),
    "vomiting": ("vomiting", "throwing up", "emesis"),
    "dizziness": ("dizziness", "dizzy", "lightheaded", "light-headed"),
    "palpitations": ("palpitations", "heart racing", "racing heart"),
    "fatigue": ("fatigue", "fatigued", "tired", "exhausted"),
    "rash": ("rash", "rashes"),
    "sore throat": ("sore throat", "throat pain", "pharyngitis"),
    "nasal congestion": ("nasal congestion", "stuffy nose", "congestion", "congested"),
    "sneezing": ("sneezing",),
    "itchy eyes": ("itchy eyes", "itchy watery eyes", "eye itching", "ocular pruritus"),
    "sinus pressure": ("sinus pressure", "facial pressure", "sinus pain"),
    "wheezing": ("wheezing", "wheezes", "wheeze"),
    "abdominal pain": ("abdominal pain", "stomach pain", "belly pain", "stomach ache"),
    "dysuria": (
        "dysuria",
        "burning with urination",
        "burning on urination",
        "painful urination",
        "burns when i pee",
        "burning when i pee",
    ),
    "urinary frequency": ("urinary frequency", "frequent urination"),
    "blood in urine": ("blood in urine", "blood in your urine", "blood in my urine", "hematuria"),
    "vaginal discharge": ("vaginal discharge",),
    "weight loss": ("weight loss",),
    "vision changes": ("vision changes", "blurry vision", "blurred vision", "visual changes"),
    "numbness": ("numbness", "tingling", "numb", "paresthesias"),
    "neck pain": ("neck pain",),
    "neck stiffness": ("neck stiffness", "stiff neck"),
    "edema": ("edema", "peripheral edema"),
    "myocardial infarction": ("myocardial infarction", "heart attack", "mi"),
    "stroke": ("stroke", "cva"),
    "colon cancer": ("colon cancer",),
    "breast cancer": ("breast cancer",),
}

# Body sites that combine with a finding "head" word: "left knee ... swollen" -> knee swelling.
SITES: dict[str, tuple[str, ...]] = {
    "knee": ("knee", "knees"),
    "shoulder": ("shoulder", "shoulders"),
    "ankle": ("ankle", "ankles"),
    "ear": ("ear", "ears", "ear drum", "eardrum", "tympanic membrane"),
    "leg": ("leg", "legs", "lower leg", "calf"),
    "back": ("back", "lower back", "low back", "lumbar"),
    "hip": ("hip", "hips"),
    "wrist": ("wrist",),
    "elbow": ("elbow",),
    "foot": ("foot", "feet"),
    "arm": ("arm", "arms"),
}

HEADS: dict[str, tuple[str, ...]] = {
    "pain": (
        "pain",
        "painful",
        "ache",
        "aches",
        "aching",
        "achy",
        "hurts",
        "hurt",
        "hurting",
        "sore",
        "soreness",
        "killing",
    ),
    "swelling": ("swelling", "swollen", "swells", "effusion"),
    "stiffness": ("stiffness", "stiff"),
    "tenderness": ("tenderness", "tender"),
    "redness": ("redness", "red", "erythema", "erythematous"),
    "warmth": ("warmth", "warm"),
    "bruising": ("bruising", "bruised", "bruise", "ecchymosis"),
    "discharge": ("discharge", "otorrhea"),
    "drainage": ("drainage", "draining"),
    "weakness": ("weakness", "weak"),
}

# --------------------------------------------------------------------- conditions
CONDITIONS: dict[str, tuple[str, ...]] = {
    "hypertension": ("hypertension", "high blood pressure", "htn"),
    "type 2 diabetes": (
        "type 2 diabetes",
        "type 2 diabetes mellitus",
        "t2dm",
        "diabetes mellitus",
        "diabetes",
    ),
    "hyperlipidemia": ("hyperlipidemia", "high cholesterol", "dyslipidemia"),
    "hypothyroidism": ("hypothyroidism", "underactive thyroid"),
    "asthma": ("asthma",),
    "depression": ("depression", "major depressive disorder"),
    "GERD": ("gerd", "gastroesophageal reflux disease", "reflux disease", "acid reflux"),
    "atrial fibrillation": ("atrial fibrillation", "afib", "a-fib", "a fib"),
    "heart failure": ("heart failure", "chf", "congestive heart failure"),
    "gout": ("gout",),
    "BPH": ("bph", "benign prostatic hyperplasia", "enlarged prostate"),
    "coronary artery disease": ("coronary artery disease", "cad"),
    "insomnia": ("insomnia",),
    "neuropathy": ("neuropathy", "peripheral neuropathy"),
    "allergic rhinitis": ("allergic rhinitis", "seasonal allergic rhinitis", "hay fever"),
    "osteoarthritis": ("osteoarthritis", "degenerative joint disease"),
    "rotator cuff strain": ("rotator cuff strain", "rotator cuff tendinitis"),
    "ankle sprain": ("ankle sprain", "sprain", "sprained ankle"),
    "otitis media": ("acute otitis media", "otitis media", "ear infection"),
    "cellulitis": ("cellulitis",),
    "low back strain": ("acute low back strain", "low back strain", "lumbar strain"),
    "sinusitis": (
        "acute bacterial sinusitis",
        "bacterial sinusitis",
        "sinusitis",
        "sinus infection",
    ),
    "urinary tract infection": (
        "uncomplicated urinary tract infection",
        "urinary tract infection",
        "uti",
        "bladder infection",
        "cystitis",
    ),
    "migraine": ("migraine without aura", "migraine", "migraines"),
}

# --------------------------------------------------------------------- allergens
# Allergen surfaces that are not single drugs in the drug lexicon (drug classes, foods, etc.).
ALLERGENS: dict[str, tuple[str, ...]] = {
    "penicillin": ("penicillin", "penicillins", "pcn"),
    "sulfa": ("sulfa", "sulfa drugs", "sulfonamides", "sulfonamide"),
    "nsaid": ("nsaids", "nsaid"),
    "cephalosporin": ("cephalosporins",),
    "latex": ("latex",),
    "peanuts": ("peanuts", "peanut"),
    "shellfish": ("shellfish",),
    "eggs": ("eggs", "egg"),
    "bee stings": ("bee stings", "bee sting"),
    "iodine contrast": ("iodine", "contrast dye", "iv contrast"),
}

ALLERGY_CUE = r"\b(?:allerg\w*|anaphyla\w*|nkda|nka)\b"
NKDA_CUE = r"\b(?:nkda|nka|no known (?:drug )?allergies|no (?:drug |medication )?allergies|none that i know of)\b"

# --------------------------------------------------------------------- medications
UNITS: dict[str, str] = {
    "mg": "mg",
    "mgs": "mg",
    "milligram": "mg",
    "milligrams": "mg",
    "mcg": "mcg",
    "micrograms": "mcg",
    "microgram": "mcg",
    "µg": "mcg",
    "ug": "mcg",
    "g": "g",
    "gram": "g",
    "grams": "g",
    "units": "units",
    "unit": "units",
    "ml": "mL",
    "milliliters": "mL",
    "milliliter": "mL",
    "puffs": "puffs",
    "puff": "puffs",
}

# ordered: the first matching pattern wins, so longer / more specific phrases come first
FREQUENCIES: tuple[tuple[str, str], ...] = (
    (
        r"in the morning and (?:at night|in the evening)|morning and night|twice (?:a|per) day|twice daily|two times (?:a|per) day|2 times (?:a|per) day|\bb\.?i\.?d\b|every 12 hours|q12h",
        "BID",
    ),
    (r"three times (?:a|per) day|3 times (?:a|per) day|\bt\.?i\.?d\b|every 8 hours|q8h", "TID"),
    (r"four times (?:a|per) day|4 times (?:a|per) day|\bq\.?i\.?d\b|every 6 hours|q6h", "QID"),
    (
        r"at bedtime|before bed|every night|nightly|at night|\bq\.?h\.?s\b|every evening|in the evening",
        "QHS",
    ),
    (r"once (?:a|per) week|once weekly|\bweekly\b", "QWEEK"),
    (
        r"once (?:a|per) day|once daily|1 time (?:a|per) day|every morning|each morning|in the morning|every day|\bdaily\b|\bq\.?d\b|\bqam\b|\bqday\b",
        "QD",
    ),
)
PRN = r"\bas needed\b|\bprn\b|\bwhen needed\b|\bas necessary\b"
# Spoken self-corrections: a dose before one of these is superseded by the dose after it.
SELF_CORRECTION = r"\bno,? wait\b|\bsorry\b|\bi mean\b|\bactually\b|\bcorrection\b"

ROUTES: tuple[tuple[str, str], ...] = (
    (r"\bby mouth\b|\borally\b|\bp\.?o\.?\b", "PO"),
    (r"\binhaled\b|\binhaler\b|\binh\b|\bpuffs?\b", "INH"),
    (r"\bsubcutaneous(?:ly)?\b|\bsubq\b|\bsc\b|\bsq\b|\binjection\b", "SC"),
    (r"\bintravenous(?:ly)?\b|\biv\b", "IV"),
    (r"\btopical(?:ly)?\b|\bcream\b|\bointment\b", "TOP"),
    (r"\bnasal spray\b|\bintranasal\b", "NAS"),
)

ACTIONS: tuple[tuple[str, str], ...] = (
    (
        r"\bdiscontinu\w*|\bd/c\b|\bstop(?:s|ped|ping)?\b|\bhold(?:ing)?\b|\bquit\b|\bcome off\b|\bcease\b",
        "stop",
    ),
    (r"\bincreas\w*|\bbump\w*|\bgo up\b|\btitrate up\b|\buptitrat\w*|\braise\b", "increase"),
    (
        r"\bdecreas\w*|\blower\b(?!\s+back)|\breduc\w*|\bcut back\b|\btaper\w*|\bgo down\b",
        "decrease",
    ),
    (
        r"\bstart(?:s|ed|ing)?\b|\bbegin\b|\binitiat\w*|\bput you on\b|\bprescrib\w*|\badd(?:ing)?\b|\bnew prescription\b|\btrial of\b",
        "start",
    ),
    (r"\bcontinu\w*|\bkeep taking\b|\bkeep\b|\bstay on\b|\bremain on\b|\bunchanged\b", "continue"),
)

# --------------------------------------------------------------------- ConText triggers
# (phrase, category, direction). direction: "forward" scopes to the right of the trigger,
# "backward" to the left. Categories: NEGATED, UNCERTAIN, HYPOTHETICAL, HISTORICAL, FAMILY,
# PSEUDO (blocks other triggers it overlaps), TERMINATE (ends any scope).
TRIGGERS: tuple[tuple[str, str, str], ...] = (
    # pseudo-triggers (longest first wins, and they consume the tokens)
    ("no increase", "PSEUDO", "forward"),
    ("no change", "PSEUDO", "forward"),
    ("not only", "PSEUDO", "forward"),
    ("no further", "PSEUDO", "forward"),
    ("no wait", "PSEUDO", "forward"),
    ("not sure", "UNCERTAIN", "forward"),
    ("not totally sure", "UNCERTAIN", "backward"),
    ("not certain", "UNCERTAIN", "forward"),
    # negation
    ("no", "NEGATED", "forward"),
    ("not", "NEGATED", "forward"),
    ("denies", "NEGATED", "forward"),
    ("denied", "NEGATED", "forward"),
    ("deny", "NEGATED", "forward"),
    ("without", "NEGATED", "forward"),
    ("negative for", "NEGATED", "forward"),
    ("free of", "NEGATED", "forward"),
    ("never", "NEGATED", "forward"),
    ("none", "NEGATED", "forward"),
    ("absence of", "NEGATED", "forward"),
    ("no evidence of", "NEGATED", "forward"),
    ("no signs of", "NEGATED", "forward"),
    ("nor", "NEGATED", "forward"),
    ("hasn't had", "NEGATED", "forward"),
    ("haven't had", "NEGATED", "forward"),
    ("doesn't have", "NEGATED", "forward"),
    ("don't have", "NEGATED", "forward"),
    ("is negative", "NEGATED", "backward"),
    ("was negative", "NEGATED", "backward"),
    ("ruled out", "NEGATED", "backward"),
    ("is absent", "NEGATED", "backward"),
    ("not present", "NEGATED", "backward"),
    ("resolved", "NEGATED", "backward"),
    # uncertainty
    ("maybe", "UNCERTAIN", "forward"),
    ("possibly", "UNCERTAIN", "forward"),
    ("possible", "UNCERTAIN", "forward"),
    ("probable", "UNCERTAIN", "forward"),
    ("probably", "UNCERTAIN", "forward"),
    ("might", "UNCERTAIN", "forward"),
    ("questionable", "UNCERTAIN", "forward"),
    ("i think", "UNCERTAIN", "forward"),
    # hypothetical
    ("if", "HYPOTHETICAL", "forward"),
    ("in case", "HYPOTHETICAL", "forward"),
    ("should you", "HYPOTHETICAL", "forward"),
    ("watch for", "HYPOTHETICAL", "forward"),
    ("return precautions", "HYPOTHETICAL", "forward"),
    ("in the event", "HYPOTHETICAL", "forward"),
    ("would", "HYPOTHETICAL", "forward"),
    # historical
    ("history of", "HISTORICAL", "forward"),
    ("in the past", "HISTORICAL", "backward"),
    ("years ago", "HISTORICAL", "backward"),
    ("as a kid", "HISTORICAL", "backward"),
    ("as a child", "HISTORICAL", "backward"),
    ("used to", "HISTORICAL", "forward"),
    ("previously", "HISTORICAL", "forward"),
    # other experiencer
    ("family history", "FAMILY", "forward"),
    ("runs in the family", "FAMILY", "backward"),
    ("my mother", "FAMILY", "forward"),
    ("my mom", "FAMILY", "forward"),
    ("my father", "FAMILY", "forward"),
    ("my dad", "FAMILY", "forward"),
    ("my brother", "FAMILY", "forward"),
    ("my sister", "FAMILY", "forward"),
    ("in father", "FAMILY", "backward"),
    ("in mother", "FAMILY", "backward"),
    ("in brother", "FAMILY", "backward"),
    ("in sister", "FAMILY", "backward"),
    ("her mother", "FAMILY", "forward"),
    ("his father", "FAMILY", "forward"),
    ("she had", "FAMILY", "forward"),
    ("he had", "FAMILY", "forward"),
    # terminators
    ("but", "TERMINATE", "both"),
    ("however", "TERMINATE", "both"),
    ("although", "TERMINATE", "both"),
    ("though", "TERMINATE", "both"),
    ("except", "TERMINATE", "both"),
    ("aside from", "TERMINATE", "both"),
    ("apart from", "TERMINATE", "both"),
    ("which", "TERMINATE", "both"),
    ("yet", "TERMINATE", "both"),
    ("whereas", "TERMINATE", "both"),
    ("reports", "TERMINATE", "both"),
    ("reported", "TERMINATE", "both"),
    ("endorses", "TERMINATE", "both"),
    ("complains of", "TERMINATE", "both"),
    ("positive for", "TERMINATE", "both"),
    ("call us", "TERMINATE", "both"),
)

FILLER_WORDS = ("um", "uh", "so", "well", "oh", "okay", "ok", "hmm", "like", "honestly")
YES_PATTERN = (
    r"^(?:yes|yeah|yep|yup|uh-huh|mm-hm|i do|a little|some|sometimes|kind of|definitely)\b"
)
NO_PATTERN = r"^(?:no|nope|nah|not really|not that i|none|never|negative)\b"
