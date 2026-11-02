"""Seeded Synthea-style encounter and transcript simulator.

Generates structured synthetic encounters (patient header, conditions, active medications with
RxNorm CUIs, allergies, vitals, findings, medication changes, follow-up) and renders each one
into a multi-turn doctor–patient dialogue. Every turn records the ground-truth fact IDs it
mentions, so evaluation can check fact coverage without trusting any extractor.

The dialogue deliberately contains things that make extraction hard: disfluencies, spoken
numbers, doses stated by the patient in reply to a question, self-corrections, bare "No."
answers to review-of-systems questions, uncertain allergies, family history, hypothetical
return precautions, and identifiers (DOB, phone) that must not leak into the note body.

This module is written for this repository; it is inspired by Synthea's encounter model but
does not run or bundle the Synthea tool. Everything it produces is fictional.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TypeVar

from clinical_soap_summarizer.data import catalog as cat
from clinical_soap_summarizer.data.numbers import format_number, number_to_words
from clinical_soap_summarizer.data.schema import (
    AllergyFact,
    ConditionFact,
    Encounter,
    FamilyHistoryFact,
    FindingFact,
    FollowUpFact,
    MedAction,
    MedicationFact,
    PatientHeader,
    Speaker,
    Transcript,
    Turn,
    VitalFact,
)

T = TypeVar("T")

SITES = ("knee", "shoulder", "ankle", "ear", "leg", "back")

# How a concept is spoken in a question ("Any ...?") and in a yes-answer.
SPOKEN: dict[str, str] = {
    "fever": "fevers",
    "chills": "chills",
    "numbness": "numbness or tingling",
    "rash": "rash",
    "weakness": "weakness",
    "chest pain": "chest pain",
    "shortness of breath": "shortness of breath",
    "neck pain": "neck pain",
    "neck stiffness": "neck stiffness",
    "knee pain": "knee pain",
    "cough": "cough",
    "sore throat": "sore throat",
    "dizziness": "dizziness",
    "vomiting": "vomiting",
    "weight loss": "weight loss",
    "dysuria": "burning with urination",
    "leg weakness": "weakness in your legs",
    "blood in urine": "blood in your urine",
    "vaginal discharge": "vaginal discharge",
    "back pain": "back pain",
    "headache": "headaches",
    "nausea": "nausea",
    "vision changes": "vision changes",
    "palpitations": "palpitations",
    "nasal congestion": "stuffy nose",
    "urinary frequency": "frequent urination",
    "sneezing": "sneezing",
    "itchy eyes": "itchy eyes",
    "sinus pressure": "sinus pressure",
    "fatigue": "fatigue",
}

HEAD_SPOKEN = {
    "pain": "pain",
    "stiffness": "stiffness",
    "swelling": "swelling",
    "tenderness": "tenderness",
    "redness": "redness",
    "warmth": "warmth",
    "bruising": "bruising",
    "discharge": "discharge",
    "drainage": "drainage",
}

FREQ_SPOKEN: dict[str, tuple[str, ...]] = {
    "QD": ("once a day", "every morning", "daily"),
    "BID": ("twice a day", "two times a day", "morning and night"),
    "TID": ("three times a day",),
    "QID": ("four times a day",),
    "QHS": ("at bedtime", "every night"),
    "PRN": ("as needed",),
}

UNIT_SPOKEN: dict[str, tuple[str, ...]] = {
    "mg": ("milligrams", "mg"),
    "mcg": ("micrograms", "mcg"),
    "units": ("units",),
}

DOCTOR_NAMES = ("Rivera", "Chen", "Okoye", "Lindgren", "Haddad", "Novak", "Sato", "Bello")
FILLERS = ("um, ", "uh, ", "you know, ", "like, ", "")
STOP_REASONS = (
    "Honestly I don't think it's doing much for me.",
    "It's been really expensive at the pharmacy.",
    "I keep forgetting to take it, to be honest.",
)
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


@dataclass
class _Dialogue:
    turns: list[Turn] = field(default_factory=list)

    def say(self, speaker: Speaker, text: str, facts: Sequence[str] = ()) -> int:
        turn_id = len(self.turns) + 1
        text = text[:1].upper() + text[1:]
        self.turns.append(Turn(turn_id=turn_id, speaker=speaker, text=text, fact_ids=list(facts)))
        return turn_id


@dataclass
class _HomeMed:
    spec: cat.DrugSpec
    strength: float
    frequency: str
    action: MedAction
    new_strength: float | None = None
    spoken_name: str = ""


class EncounterSimulator:
    """Deterministic generator: the same (seed, index) always yields the same encounter."""

    def __init__(self, seed: int = 42) -> None:
        self.seed = seed

    # ------------------------------------------------------------------ public
    def generate(self, n: int) -> list[Encounter]:
        return [self.encounter(i) for i in range(n)]

    def encounter(self, index: int) -> Encounter:
        rng = random.Random(self.seed * 1_000_003 + index)
        eid = f"E{index + 1:04d}"
        return _EncounterBuilder(eid, rng).build()


class _EncounterBuilder:
    def __init__(self, eid: str, rng: random.Random) -> None:
        self.eid = eid
        self.rng = rng
        self.d = _Dialogue()
        self.hard: set[str] = set()
        self.findings: list[FindingFact] = []
        self._sx = 0

    # ---------------------------------------------------------------- helpers
    def pick(self, seq: Sequence[T]) -> T:
        return seq[self.rng.randrange(len(seq))]

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def filler(self) -> str:
        return self.pick(FILLERS) if self.chance(0.5) else ""

    def finding(
        self, concept: str, present: bool, lat: str | None, source: str = "history"
    ) -> FindingFact:
        self._sx += 1
        fact = FindingFact(
            fact_id=f"{self.eid}-SX-{self._sx}",
            concept=concept,
            present=present,
            laterality=lat,  # type: ignore[arg-type]
            source=source,  # type: ignore[arg-type]
        )
        self.findings.append(fact)
        return fact

    def spoken_concept(self, concept: str, lat: str | None) -> str:
        parts = concept.split(" ", 1)
        if parts[0] in SITES and len(parts) == 2 and parts[1] in HEAD_SPOKEN:
            site, head = parts
            where = f"your {lat} {site}" if lat else f"your {site}"
            return f"{HEAD_SPOKEN[head]} in {where}"
        return SPOKEN.get(concept, concept)

    def dose_phrase(self, strength: float, unit: str, words: bool) -> str:
        number = number_to_words(strength) if words else format_number(strength)
        return f"{number} {self.pick(UNIT_SPOKEN[unit])}"

    # ------------------------------------------------------------------ build
    def build(self) -> Encounter:
        rng = self.rng
        header = self._header()
        pres = self._presentation()
        lat = self.pick(("left", "right")) if pres.lateral else None

        chronic_names = self._chronic(pres)
        allergies, nkda, blocked_classes, blocked_drugs = self._allergies()
        home = self._home_meds(chronic_names, blocked_classes, blocked_drugs)
        new_meds = self._new_meds(pres, chronic_names, home, blocked_classes, blocked_drugs)

        # facts -------------------------------------------------------------
        conditions: list[ConditionFact] = []
        if pres.key != "chronic_followup":
            conditions.append(
                ConditionFact(
                    fact_id=f"{self.eid}-COND-1",
                    name=pres.assessment.replace("{lat}", lat or ""),
                    chronic=False,
                    laterality=lat,  # type: ignore[arg-type]
                )
            )
        for name in chronic_names:
            conditions.append(
                ConditionFact(
                    fact_id=f"{self.eid}-COND-{len(conditions) + 1}", name=name, chronic=True
                )
            )

        med_facts: list[MedicationFact] = []
        for m in [*home, *new_meds]:
            med_facts.append(
                MedicationFact(
                    fact_id=f"{self.eid}-MED-{len(med_facts) + 1}",
                    generic=m.spec.generic,
                    rxcui=m.spec.rxcui,
                    spoken_name=m.spoken_name,
                    strength=m.new_strength if m.new_strength is not None else m.strength,
                    unit=m.spec.unit,
                    frequency=None if m.frequency == "PRN" else m.frequency,
                    route=m.spec.route,
                    action=m.action,
                    previous_strength=m.strength if m.new_strength is not None else None,
                    prn=m.frequency == "PRN",
                )
            )
        med_by_generic = {f.generic: f for f in med_facts}

        fever_present = pres.fever and self.chance(0.6)
        vitals = self._vitals(fever_present)
        fh = self._family_history()
        fu_amount, fu_period = pres.follow_up
        follow_up = FollowUpFact(
            fact_id=f"{self.eid}-FU",
            amount=fu_amount,
            period=fu_period,  # type: ignore[arg-type]
        )

        # dialogue ----------------------------------------------------------
        d = self.d
        first = header.name.split()[0]
        doc = self.pick(DOCTOR_NAMES)
        if pres.key == "chronic_followup":
            d.say("doctor", f"Good to see you again, {first}. I'm Dr. {doc}. How have things been?")
        else:
            d.say("doctor", f"Hi {first}, I'm Dr. {doc}. What brings you in today?")

        if self.chance(0.5):
            self.hard.add("dob_in_transcript")
            dob = date.fromisoformat(header.dob)
            d.say("doctor", "Before we start, can you confirm your date of birth for me?")
            d.say("patient", f"Sure, it's {MONTHS[dob.month - 1]} {dob.day}, {dob.year}.")
            d.say("doctor", "Thank you. So what's going on?")

        # chief complaint (first positive finding)
        positives = list(pres.positives)
        concept0, lateral0 = positives[0]
        cc_fact = self.finding(concept0, True, lat if lateral0 else None)
        dur = self.pick(
            ("two weeks", "three weeks", "about a week", "four days", "a couple of days")
        )
        phrase = self.pick(pres.complaint_phrases).format(
            lat=lat or "",
            dur=dur,
            chronic_spoken=cat.CHRONIC[chronic_names[0]].spoken if chronic_names else "",
        )
        d.say(
            "patient",
            f"{self.filler().capitalize()}{phrase}.".replace("  ", " "),
            [cc_fact.fact_id],
        )

        for concept, lateral in positives[1:]:
            f = self.finding(concept, True, lat if lateral else None)
            d.say("doctor", f"Any {self.spoken_concept(concept, f.laterality)}?", [f.fact_id])
            answer = self.pick(("Yeah, a little.", "Yes, mostly at night.", "Uh, yeah, some."))
            d.say("patient", answer, [f.fact_id])

        if pres.fever:
            f = self.finding("fever", fever_present, None)
            d.say("doctor", "Have you had any fevers?", [f.fact_id])
            if fever_present:
                d.say(
                    "patient",
                    "Yeah, I felt really hot last night, I think it was like 101.",
                    [f.fact_id],
                )
            else:
                d.say("patient", "No, no fever.", [f.fact_id])

        # review of systems negatives
        pool = [c for c in pres.ros_negative_pool if c != "fever" or not pres.fever]
        pool = [c for c in pool if c not in {p for p, _ in positives}]
        negs = rng.sample(pool, k=min(len(pool), rng.randint(2, 4)))
        for group in _chunks(negs, rng):
            facts = [self.finding(c, False, None) for c in group]
            ids = [f.fact_id for f in facts]
            spoken = " or ".join(self.spoken_concept(c, None) for c in group)
            d.say("doctor", f"Any {spoken}?", ids)
            if self.chance(0.5):
                self.hard.add("bare_negative_answer")
                d.say(
                    "patient",
                    self.pick(("No.", "Nope.", "No, none of that.", "Not that I've noticed.")),
                    ids,
                )
            else:
                d.say("patient", f"No, {self.filler()}no {spoken}.", ids)

        # family history
        if fh:
            self.hard.add("family_history")
            d.say("doctor", "Any medical problems that run in your family?")
            spoken_fh = next(s for s, c in cat.FAMILY_HISTORY if c == fh.concept)
            d.say("patient", f"My {fh.relative} had {spoken_fh}.", [fh.fact_id])

        # medication review
        if home:
            d.say("doctor", "Let's go over your medications.")
        correction_target = self.pick(home) if home and self.chance(0.08) else None
        for m in home:
            fact = med_by_generic[m.spec.generic]
            self._review_med(m, fact.fact_id, correction=m is correction_target)
            if m.action == "stop":
                d.say("doctor", f"How is the {m.spoken_name} working for you?", [fact.fact_id])
                d.say("patient", self.pick(STOP_REASONS))

        # allergies
        self._allergy_dialogue(allergies, nkda)

        # vitals
        self._vitals_dialogue(vitals)

        # exam
        self._exam(pres, lat)

        # assessment
        for c in conditions:
            if c.chronic:
                continue
            d.say("doctor", f"So, I think this is {c.name}.", [c.fact_id])
            d.say("patient", self.pick(("Okay.", "Oh, okay.", "That makes sense.")))
        for c in conditions:
            if not c.chronic:
                continue
            d.say(
                "doctor",
                f"Your {c.name} looks {self.pick(('stable', 'pretty well controlled'))}.",
                [c.fact_id],
            )

        # plan
        plan_order = [*new_meds, *[m for m in home if m.action != "continue"]]
        plan_order += [m for m in home if m.action == "continue"]
        skipped_any = False
        for m in plan_order:
            fact = med_by_generic[m.spec.generic]
            if m.action == "continue" and m in home and self.chance(0.12):
                skipped_any = True
                continue
            self._plan_med(m, fact.fact_id)
            d.say("patient", self.pick(("Okay.", "Sounds good.", "Will do.", "Got it.")))
        if skipped_any:
            self.hard.add("implicit_continue")
            d.say("doctor", "Everything else stays the same.")

        if self.chance(0.6) and negs:
            self.hard.add("hypothetical_precaution")
            warn = negs[0]
            d.say(
                "doctor",
                f"If you get any {self.spoken_concept(warn, None)}, call us or go to the ER.",
            )

        fu_words = number_to_words(fu_amount) if self.chance(0.5) else str(fu_amount)
        fu_unit = fu_period if fu_amount != 1 else fu_period.rstrip("s")
        d.say(
            "doctor",
            self.pick(
                (
                    f"Let's have you come back in {fu_words} {fu_unit}.",
                    f"I'd like to see you again in {fu_words} {fu_unit}.",
                    f"Follow up with me in {fu_words} {fu_unit}.",
                )
            ),
            [follow_up.fact_id],
        )
        if self.chance(0.2):
            self.hard.add("phone_in_transcript")
            d.say("doctor", f"Is the best number to reach you still {header.phone}?")
            d.say("patient", "Yes, that's right.")
        d.say("patient", "Thanks, doctor.")
        d.say("doctor", "Take care.")

        return Encounter(
            encounter_id=self.eid,
            header=header,
            visit_type=pres.key,
            conditions=conditions,
            medications=med_facts,
            allergies=allergies,
            nkda=nkda,
            findings=self.findings,
            vitals=vitals,
            family_history=[fh] if fh else [],
            follow_up=follow_up,
            hard_cases=sorted(self.hard),
            transcript=Transcript(encounter_id=self.eid, source="synthea-sim", turns=d.turns),
        )

    # ----------------------------------------------------------- sub-builders
    def _header(self) -> PatientHeader:
        rng = self.rng
        sex = self.pick(("F", "M"))
        first = self.pick(cat.FIRST_NAMES_F if sex == "F" else cat.FIRST_NAMES_M)
        last = self.pick(cat.LAST_NAMES)
        visit = date(2026, 1, 5) + timedelta(days=rng.randrange(0, 280))
        age = rng.randint(24, 86)
        dob = date(visit.year - age, rng.randint(1, 12), rng.randint(1, 28))
        return PatientHeader(
            name=f"{first} {last}",
            dob=dob.isoformat(),
            mrn=f"{rng.randrange(10_000_000, 99_999_999)}",
            sex=sex,  # type: ignore[arg-type]
            age=age,
            phone=f"(555) 555-01{rng.randrange(0, 100):02d}",
            encounter_date=visit.isoformat(),
        )

    def _presentation(self) -> cat.Presentation:
        keys = list(cat.PRESENTATIONS)
        weights = [3.0 if k == "chronic_followup" else 1.0 for k in keys]
        return cat.PRESENTATIONS[self.rng.choices(keys, weights=weights)[0]]

    def _chronic(self, pres: cat.Presentation) -> list[str]:
        if pres.key == "chronic_followup":
            k = self.rng.choice((1, 1, 2, 2, 3))
        else:
            k = self.rng.choice((0, 1, 1, 2))
        return self.rng.sample(list(cat.CHRONIC), k=k)

    def _allergies(self) -> tuple[list[AllergyFact], bool, set[str], set[str]]:
        if self.chance(0.45):
            return [], True, set(), set()
        n = 2 if self.chance(0.15) else 1
        specs: list[cat.AllergenSpec] = []
        while len(specs) < n:
            spec = self.rng.choices(cat.ALLERGENS, weights=[a.weight for a in cat.ALLERGENS])[0]
            if spec not in specs:
                specs.append(spec)
        facts = []
        blocked_classes: set[str] = set()
        blocked_drugs: set[str] = set()
        for k, spec in enumerate(specs, start=1):
            uncertain = self.chance(0.2)
            if uncertain:
                self.hard.add("uncertain_allergy")
            facts.append(
                AllergyFact(
                    fact_id=f"{self.eid}-ALG-{k}",
                    substance=spec.substance,
                    reaction=self.pick(spec.reactions),
                    uncertain=uncertain,
                )
            )
            blocked_classes.update(spec.blocks_classes)
            blocked_drugs.add(spec.substance)
        return facts, False, blocked_classes, blocked_drugs

    def _allowed(
        self, spec: cat.DrugSpec, blocked_classes: set[str], blocked_drugs: set[str]
    ) -> bool:
        return spec.generic not in blocked_drugs and not (set(spec.classes) & blocked_classes)

    def _spoken_name(self, spec: cat.DrugSpec) -> str:
        if spec.brands and self.chance(0.45):
            self.hard.add("brand_name")
            return self.pick(spec.brands)
        return spec.generic

    def _home_meds(
        self, chronic: list[str], blocked_classes: set[str], blocked_drugs: set[str]
    ) -> list[_HomeMed]:
        meds: list[_HomeMed] = []
        used: set[str] = set()
        for name in chronic:
            cond = cat.CHRONIC[name]
            n = 2 if name in {"hypertension", "type 2 diabetes"} and self.chance(0.3) else 1
            options = [cat.DRUGS[g] for g in cond.drugs if g not in used]
            options = [s for s in options if self._allowed(s, blocked_classes, blocked_drugs)]
            for spec in self.rng.sample(options, k=min(n, len(options))):
                used.add(spec.generic)
                meds.append(self._home(spec))
        if self.chance(0.2):
            otc = cat.DRUGS[self.pick(("acetaminophen", "ibuprofen"))]
            if otc.generic not in used and self._allowed(otc, blocked_classes, blocked_drugs):
                m = _HomeMed(
                    otc, otc.strengths[0], "PRN", "continue", spoken_name=self._spoken_name(otc)
                )
                meds.append(m)
        return meds

    def _home(self, spec: cat.DrugSpec) -> _HomeMed:
        strengths = spec.strengths
        idx = self.rng.randrange(len(strengths))
        r = self.rng.random()
        action: MedAction = "continue"
        new: float | None = None
        if r < 0.10 and idx + 1 < len(strengths):
            action, new = "increase", strengths[idx + 1]
        elif 0.10 <= r < 0.16 and idx > 0:
            action, new = "decrease", strengths[idx - 1]
        elif 0.16 <= r < 0.27:
            action = "stop"
        return _HomeMed(spec, strengths[idx], spec.frequency, action, new, self._spoken_name(spec))

    def _new_meds(
        self,
        pres: cat.Presentation,
        chronic: list[str],
        home: list[_HomeMed],
        blocked_classes: set[str],
        blocked_drugs: set[str],
    ) -> list[_HomeMed]:
        on = {m.spec.generic for m in home}
        candidates = list(pres.treatments)
        if not candidates and chronic and self.chance(0.3):
            candidates = [g for g in cat.CHRONIC[chronic[0]].drugs if g not in on]
        for generic in candidates:
            spec = cat.DRUGS[generic]
            if generic in on or not self._allowed(spec, blocked_classes, blocked_drugs):
                continue
            # an NSAID on top of a home NSAID is replaced, not added
            if "nsaid" in spec.classes:
                for m in home:
                    if "nsaid" in m.spec.classes and m.spec.generic != "aspirin":
                        m.action = "stop"
                        m.new_strength = None
            return [
                _HomeMed(
                    spec, spec.strengths[0], spec.frequency, "start", None, self._spoken_name(spec)
                )
            ]
        return []

    def _vitals(self, fever: bool) -> list[VitalFact]:
        rng = self.rng
        sys_bp = rng.randint(108, 162)
        dia = rng.randint(64, min(98, sys_bp - 30))
        temp = round(rng.uniform(100.6, 102.4), 1) if fever else round(rng.uniform(97.6, 99.0), 1)
        return [
            VitalFact(
                fact_id=f"{self.eid}-VIT-BP", kind="bp", value=sys_bp, value2=dia, unit="mmHg"
            ),
            VitalFact(
                fact_id=f"{self.eid}-VIT-HR", kind="hr", value=rng.randint(56, 104), unit="bpm"
            ),
            VitalFact(fact_id=f"{self.eid}-VIT-TEMP", kind="temp", value=temp, unit="F"),
            VitalFact(
                fact_id=f"{self.eid}-VIT-SPO2", kind="spo2", value=rng.randint(93, 100), unit="%"
            ),
            VitalFact(
                fact_id=f"{self.eid}-VIT-WT", kind="weight", value=rng.randint(118, 262), unit="lb"
            ),
        ]

    def _family_history(self) -> FamilyHistoryFact | None:
        if not self.chance(0.3):
            return None
        relative = self.pick(cat.RELATIVES)
        _, concept = self.pick(cat.FAMILY_HISTORY)
        return FamilyHistoryFact(fact_id=f"{self.eid}-FH-1", relative=relative, concept=concept)

    # ------------------------------------------------------------- dialogue
    def _review_med(self, m: _HomeMed, fact_id: str, correction: bool) -> None:
        d = self.d
        spec = m.spec
        name = m.spoken_name
        freq = self.pick(FREQ_SPOKEN[m.frequency])
        if correction:
            self.hard.add("dose_self_correction")
            wrong = next((s for s in spec.strengths if s != m.strength), m.strength * 2)
            d.say("doctor", f"And the {name}, what dose are you on?", [fact_id])
            unit = self.pick(UNIT_SPOKEN[spec.unit])
            d.say(
                "patient",
                f"Um, {format_number(wrong)} {unit}, no wait, {format_number(m.strength)} "
                f"{unit}, {freq}.",
                [fact_id],
            )
            return
        if self.chance(0.35):
            self.hard.add("patient_states_dose")
            words = self.chance(0.5)
            if words:
                self.hard.add("number_words")
            d.say("doctor", f"And the {name}, how are you taking that?", [fact_id])
            hedge = "I think it's " if self.chance(0.25) else ""
            d.say(
                "patient",
                f"{self.filler().capitalize()}{hedge}{self.dose_phrase(m.strength, spec.unit, words)}, {freq}.",
                [fact_id],
            )
            return
        d.say(
            "doctor",
            f"You're taking {name} {self.dose_phrase(m.strength, spec.unit, False)} {freq}, is that right?",
            [fact_id],
        )
        d.say("patient", self.pick(("Yes.", "Yep, that's right.", "Mm-hm, yeah.")), [fact_id])

    def _allergy_dialogue(self, allergies: list[AllergyFact], nkda: bool) -> None:
        d = self.d
        d.say(
            "doctor",
            self.pick(("Any allergies to medications?", "Do you have any drug allergies?")),
        )
        if nkda:
            d.say(
                "patient",
                self.pick(("No, no allergies.", "None that I know of.", "Nope, no allergies.")),
            )
            return
        spoken = {
            a.substance: next(s for s in cat.ALLERGENS if s.substance == a.substance)
            for a in allergies
        }
        parts = []
        ids = []
        for a in allergies:
            name = self.pick(spoken[a.substance].spoken)
            ids.append(a.fact_id)
            if a.uncertain:
                parts.append(
                    f"I think maybe {name}? My mom said I got {a.reaction} as a kid, I'm not totally sure"
                )
            else:
                parts.append(
                    self.pick(
                        (
                            f"{name}, I get {a.reaction}",
                            f"yeah, {name}, I got {a.reaction} last time",
                        )
                    )
                )
        text = ". ".join([parts[0][0].upper() + parts[0][1:], *[f"Also {p}" for p in parts[1:]]])
        text += "."
        d.say("patient", text, ids)

    def _vitals_dialogue(self, vitals: list[VitalFact]) -> None:
        d = self.d
        v = {x.kind: x for x in vitals}
        bp = f"blood pressure is {format_number(v['bp'].value)} over {format_number(v['bp'].value2 or 0)}"
        hr = f"heart rate {format_number(v['hr'].value)}"
        temp = f"temperature {v['temp'].value:.1f}"
        spo2 = f"oxygen saturation {format_number(v['spo2'].value)} percent"
        wt = f"weight is {format_number(v['weight'].value)} pounds"
        if self.chance(0.3):
            self.hard.add("split_vitals")
            d.say("doctor", f"Okay, your {bp}, {hr}.", [v["bp"].fact_id, v["hr"].fact_id])
            d.say("patient", "Is that okay?")
            d.say(
                "doctor",
                f"It's fine. And {temp}, {spo2}, and your {wt}.",
                [v["temp"].fact_id, v["spo2"].fact_id, v["weight"].fact_id],
            )
        else:
            d.say(
                "doctor",
                f"Okay, your vitals today: {bp}, {hr}, {temp}, {spo2}, and your {wt}.",
                [x.fact_id for x in vitals],
            )

    def _exam(self, pres: cat.Presentation, lat: str | None) -> None:
        d = self.d
        site = next((c.split()[0] for c, _ in pres.positives if c.split()[0] in SITES), None)
        pos = [
            self.finding(c, True, lat if lateral else None, "exam")
            for c, lateral in pres.exam_positive
        ]
        neg_concepts = [
            f"{site} {h}" if site and h in HEAD_SPOKEN else h for h in pres.exam_negative
        ]
        neg = [
            self.finding(c, False, lat if c.split()[0] == site and pres.lateral else None, "exam")
            for c in neg_concepts
        ]
        d.say("doctor", "Let me take a look.")
        if pos and site:
            heads = " and ".join(HEAD_SPOKEN[f.concept.split(" ", 1)[1]] for f in pos)
            where = f"{lat} {site}" if lat else site
            neg_heads = " or ".join(
                HEAD_SPOKEN.get(f.concept.split(" ", 1)[1], f.concept)
                if f.concept.startswith(site)
                else f.concept
                for f in neg
            )
            text = f"On exam, your {where} has some {heads}"
            text += f", but no {neg_heads}." if neg else "."
            d.say("doctor", text, [f.fact_id for f in [*pos, *neg]])
        elif neg:
            spoken = " or ".join(
                f"{HEAD_SPOKEN[f.concept.split(' ', 1)[1]]} over your {site}"
                if site and f.concept.startswith(site)
                else f.concept
                for f in neg
            )
            d.say("doctor", f"On exam, there's no {spoken}.", [f.fact_id for f in neg])

    def _plan_med(self, m: _HomeMed, fact_id: str) -> None:
        d = self.d
        spec = m.spec
        name = m.spoken_name
        freq = self.pick(FREQ_SPOKEN[m.frequency])
        dose = self.dose_phrase(m.strength, spec.unit, False)
        if m.action == "start":
            text = self.pick(
                (
                    f"I'm going to start you on {name} {dose} {freq}.",
                    f"Let's start {name} {dose} {freq}.",
                )
            )
        elif m.action == "stop":
            text = self.pick(
                (f"Let's go ahead and stop the {name}.", f"I want you to stop taking the {name}.")
            )
        elif m.action == "increase":
            new = self.dose_phrase(m.new_strength or m.strength, spec.unit, False)
            text = self.pick(
                (
                    f"Let's increase your {name} from {format_number(m.strength)} to {new} {freq}.",
                    f"I want to bump the {name} up to {new} {freq}.",
                )
            )
        elif m.action == "decrease":
            new = self.dose_phrase(m.new_strength or m.strength, spec.unit, False)
            text = self.pick(
                (
                    f"Let's lower the {name} to {new} {freq}.",
                    f"Let's decrease the {name} to {new} {freq}.",
                )
            )
        else:
            text = self.pick(
                (
                    f"Keep taking the {name} {dose} {freq}.",
                    f"Continue the {name} {dose} {freq}.",
                    f"Continue your {name} as is.",
                )
            )
        d.say("doctor", text, [fact_id])


def _chunks(items: list[str], rng: random.Random) -> list[list[str]]:
    out: list[list[str]] = []
    i = 0
    while i < len(items):
        size = 2 if rng.random() < 0.5 and i + 1 < len(items) else 1
        out.append(items[i : i + size])
        i += size
    return out


def simulate(n: int = 200, seed: int = 42) -> list[Encounter]:
    return EncounterSimulator(seed).generate(n)
