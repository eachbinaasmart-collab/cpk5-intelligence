"""Fictitious declaration fixtures ONLY; hashes, coefficients and labels are fake.
The learned preflight must not authenticate these or produce any predictions.
"""
import unittest
from datetime import datetime, timedelta, timezone

from app.extension_contracts import FactorCell, FactorMatrixV1, FactorSpec, Provenance
from app.ric_full_challenger import matrix_digest
from app.ric_full_learned_contracts import (
    Analogue, AnalogueSet, CalibrationEvidence, CellProof, ContextFact, ContextScope,
    Estimate, FactorRef, FAMILY_FACTORS, CONTEXT_UNITS, LearnedRegistryV1, LearnedScenario, LearnedTerm,
    RosterMember, Support, SupportPolicy, TargetBindingV1, TrainingEvidence, Transformation,
    TransformRef, _sha, descriptive_gap_profile, preflight_learned, parse_learned_wire,
)

T=datetime(2030,1,2,12,tzinfo=timezone.utc)
ENGINE="e"*40
BASE_REASONS={"AUTHENTICATION_NOT_CONNECTED","LEARNED_EXECUTION_DISABLED"}
ESSENTIAL={
    "PLAT":("weight_kg","stall"),
    "HAIES":("weight_kg","obstacle_profile"),
    "STEEPLE_CHASE":("weight_kg","obstacle_profile"),
    "ATTELE_VOLTE":("shoeing","recul_m","gains_carriere_raw"),
    "ATTELE_AUTOSTART":("shoeing","position","autostart_line","gains_carriere_raw"),
}


def scope(family="PLAT",**overrides):
    trot=family.startswith("ATTELE")
    d=dict(family=family,start={"ATTELE_VOLTE":"VOLTE","ATTELE_AUTOSTART":"AUTOSTART"}.get(family,"NOT_APPLICABLE"),
           track="FICTIF",layout="FIXTURE",surface="CENDREE" if trot else "GAZON",
           surface_detail=None,distance_m=2000,class_key="CLASS_FIXTURE",eligibility_key="ELIGIBILITY_FIXTURE",handicap="DISTANCE_M" if family=="ATTELE_VOLTE" else
           "NONE" if trot else "WEIGHT_KG",going_status="OBSERVED",going_code="FICTIF_GOING",going_scale="FICTIVE_SCALE")
    return ContextScope(**(d|overrides))


def learnt(s=None):
    # These numbers are deliberately fictional schema exercises: not effects.
    s=s or scope()
    support=Support(context_sha256=s.sha256,cohort_manifest_sha256="a"*64,
                    quinte_races=2,ordinary_races=3,starts=50,distinct_horses=20)
    def est(value,lo,hi):
        return Estimate(estimate=value,lower=lo,upper=hi,interval_level=0.9,
                        uncertainty_method="BOOTSTRAP",support=support)
    def tr(name):
        k,unit=FAMILY_FACTORS[s.family][name]
        cat=k=="CATEGORY"
        level=s.surface if name=="surface" else s.going_code if name=="going" else "FICTIF"
        return Transformation(name=name,version=1,factor=FactorRef(name=name,version=1,unit=unit),
                              kind="CATEGORY_INDICATOR" if cat else "IDENTITY_NUMERIC",support=support,
                              center=None,scale=None,category=level if cat else None,
                              output_unit="dimensionless" if cat else unit,
                              numeric_min=None if cat else 0.,numeric_max=None if cat else 10000.,
                              supported_categories=(level,"ANOTHER_FIXTURE") if cat else ())
    transforms=tuple(tr(n) for n in ("age","surface","going","rain_mm"))
    def refs(*names):
        return tuple(TransformRef(name=n,version=1) for n in names)
    terms=(LearnedTerm(name="age_fixture",transforms=refs("age"),coefficient=est(1.,0.,2.)),
           LearnedTerm(name="weather_surface_going_fixture",
                       transforms=refs("rain_mm","surface","going"),coefficient=est(-1.,-2.,0.)))
    scenario=LearnedScenario(name="fixture",mechanism="PACE",definition_sha256="6"*64,phase_evidence_manifest_sha256="7"*64,
                              evidence_kind="OFFICIAL_MEASURED_EVENTS",weight=est(1.,0.8,1.),
                              noise_sd=est(1.,0.5,2.),incident_intercept=est(-1.,-2.,0.),
                              score_terms=terms,incident_terms=(LearnedTerm(name="risk_fixture",
                              transforms=refs("age"),coefficient=est(0.5,0.,1.)),))
    return LearnedRegistryV1(artifact_id="FICTIF",version=1,base_engine_sha=ENGINE,
        artifact_content_sha256="b"*64,score_link="GAUSSIAN_LATENT",incident_link="LOGIT",scope=s,support_policy=SupportPolicy(policy_sha256="c"*64,
        declared_at=T-timedelta(days=100),min_training_races=2,min_training_starts=10,min_distinct_horses=5,
        min_target_calibration_races=2),training=TrainingEvidence(method="FICTIF",method_version=1,
        d1_dataset_sha256="d"*64,receipt_manifest_sha256="e"*64,cohort=support,
        latest_label_event_at=T-timedelta(days=80),latest_label_available_at=T-timedelta(days=79),
        training_cutoff=T-timedelta(days=70),fitted_at=T-timedelta(days=69)),
        calibration=CalibrationEvidence(population="QUINTE_VERIFIED",context_sha256=s.sha256,
        manifest_sha256="f"*64,artifact_sha256="8"*64,race_count=2,first_event_at=T-timedelta(days=50),
        last_event_at=T-timedelta(days=40),last_label_available_at=T-timedelta(days=39),
        calibrated_at=T-timedelta(days=30)),published_at=T-timedelta(days=29),
        transformations=transforms,scenarios=(scenario,))


def fixture(reg=None):
    reg=reg or learnt()
    s=reg.scope
    # Mock labels exercise rejection/structural binding; not authentic D1.
    source=Provenance(provider="FIXTURE",provider_version=1,kind="D1_VERIFIED_PRE_RACE",
                      reference="synthetic-test",payload_sha256="1"*64,
                      available_at=T-timedelta(minutes=2),captured_at=T-timedelta(minutes=1))
    keys={t.factor.name for t in reg.transformations}|set(ESSENTIAL[s.family])|{
        "normalized_class","course_fit","pace","runner_distance_m","distance_m"}
    specs=tuple(FactorSpec(name=k,version=1,value_type=FAMILY_FACTORS[s.family][k][0]) for k in sorted(keys))
    def val(k,n):
        if k=="surface": return s.surface
        if k=="going": return s.going_code
        if k in ("runner_distance_m","distance_m"): return s.distance_m
        return "FICTIF" if FAMILY_FACTORS[s.family][k][0]=="CATEGORY" else n
    m=FactorMatrixV1(race_id="2030-01-02/R1/C3",population="QUINTE_PLUS",as_of=T,
        scheduled_start=T+timedelta(hours=2),roster=tuple(range(1,7)),specs=specs,
        cells=tuple(FactorCell(number=n,factor=k,factor_version=1,status="OBSERVED",value=val(k,n),
                              source=source) for n in range(1,7) for k in sorted(keys)))
    members=tuple(RosterMember(number=n,horse_id=f"FICTIVE-{n}",source=source) for n in m.roster)
    proofs=tuple(CellProof(number=c.number,horse_id=f"FICTIVE-{c.number}",
                           factor=FactorRef(name=c.factor,version=1,unit=FAMILY_FACTORS[s.family][c.factor][1]),
                           source=source,value_sha256=_sha(c.value),quality="VERIFIED_DECLARATION") for c in m.cells)
    analogues=tuple(AnalogueSet(horse_id=r.horse_id,rule_sha256="3"*64,
        rule_fixed_at=T-timedelta(days=3),outcomes_consulted_at=T-timedelta(days=2),excluded_count=0,
        selected=(Analogue(race_id="2029-12-01/R1/C1",horse_id=r.horse_id,
                           context_sha256=s.sha256,event_at=datetime(2029,12,1,12,tzinfo=timezone.utc),
                           available_at=T-timedelta(days=10),
                           source_sha256="4"*64,counterexample=True),)) for r in members)
    t=TargetBindingV1(race_id=m.race_id,population="QUINTE_VERIFIED",cutoff=T,
        scheduled_start=m.scheduled_start,matrix_sha256=matrix_digest(m),
        registry_sha256=reg.sha256,artifact_content_sha256=reg.artifact_content_sha256,
        training_receipt_manifest_sha256=reg.training.receipt_manifest_sha256,
        calibration_artifact_sha256=reg.calibration.artifact_sha256,
        base_engine_sha=reg.base_engine_sha,context=s,designation_source=source,roster=members,
        context_facts=tuple(ContextFact(field=k,value_sha256=_sha(v),source=source,unit=CONTEXT_UNITS[k],
                            quality="NOT_APPLICABLE" if v is None else "VERIFIED_DECLARATION")
                            for k,v in s.model_dump(mode="json").items()),
        cells=proofs,analogues=analogues,pre_race_snapshot_sha256s=("1"*64,"2"*64),
        receipt_sha256="5"*64,server_committed_at=T-timedelta(seconds=30))
    return m,t,reg


def pre(m,t,r):
    return preflight_learned(m,target=t,registry=r,expected_base_engine_sha=ENGINE)


def check_registry(r):
    return LearnedRegistryV1.model_validate_json(r.model_dump_json())


def check_target(t):
    return TargetBindingV1.model_validate_json(t.model_dump_json())


class LearnedContractTests(unittest.TestCase):
    def test_all_five_families_exact_structures_never_predict(self):
        for family in ESSENTIAL:
            with self.subTest(family=family):
                r=learnt(scope(family))
                m,t,r=fixture(r)
                a=pre(m,t,r)
                self.assertEqual(set(a.reasons),BASE_REASONS)
                self.assertEqual(a.status,"ABSTAIN")
                self.assertFalse(a.certified)
                self.assertEqual(a.roster,m.roster)
                self.assertTrue(all(not x[1] for x in a.missing_by_runner))
                self.assertFalse(hasattr(a,"p5"))

    def test_no_cross_discipline_start_surface_distance_handicap_transfer(self):
        for source,destination in (
            (scope("HAIES"),scope("STEEPLE_CHASE")),
            (scope("ATTELE_VOLTE"),scope("ATTELE_AUTOSTART")),
            (scope(),scope(surface="PSF")),
            (scope(),scope(distance_m=2100)),
            (scope(),scope(handicap="NONE"))):
            m,t,_=fixture(learnt(source))
            self.assertIn("NO_EXACT_CONTEXT_SUPPORT",pre(m,t,learnt(destination)).reasons)

    def test_start_unknown_or_galop_handicap_wrong_rejected(self):
        with self.assertRaises(ValueError):
            scope("ATTELE_VOLTE",start="UNKNOWN")
        with self.assertRaisesRegex(ValueError,"START_FAMILY_MISMATCH"):
            scope("ATTELE_AUTOSTART",start="VOLTE")
        with self.assertRaisesRegex(ValueError,"HANDICAP_FAMILY_MISMATCH"):
            scope("HAIES",handicap="DISTANCE_M")

    def test_going_not_weather_and_missing_not_applicable(self):
        with self.assertRaisesRegex(ValueError,"GOING_CODE_AND_SCALE_REQUIRED"):
            scope(going_code=None)
        with self.assertRaisesRegex(ValueError,"GOING_NOT_APPLICABLE_CONFLICT"):
            scope(going_status="NOT_APPLICABLE",going_code=None,going_scale=None)
        s=scope(surface="PSF",going_status="NOT_APPLICABLE",going_code=None,going_scale=None)
        self.assertEqual(s.going_status,"NOT_APPLICABLE")

    def test_unknown_or_ordinary_no_target_population(self):
        m,t,r=fixture()
        for pop in ("UNKNOWN","ORDINARY_AUXILIARY"):
            self.assertIn("POPULATION_NOT_TARGET",pre(m,t.model_copy(update={"population":pop}),r).reasons)
        m=m.model_copy(update={"population":"ORDINARY"})
        self.assertIn("POPULATION_NOT_TARGET",pre(m,t,r).reasons)

    def test_missing_registry_and_binding_abstain(self):
        m,_,_=fixture()
        a=pre(m,None,None)
        self.assertIn("NO_VERIFIED_TARGET_BINDING",a.reasons)
        self.assertIn("NO_VERIFIED_EFFECT_REGISTRY",a.reasons)

    def test_unknown_comparables_and_wrong_context_never_zero(self):
        m,t,r=fixture()
        a=pre(m,t.model_copy(update={"analogues":()}),r)
        self.assertIn("NO_EXACT_PRIOR_COMPARABLES",a.reasons)
        self.assertTrue(all("course_fit:NO_VERIFIED_COMPARABLE" in x[1] for x in a.missing_by_runner))
        old=t.analogues[0]
        wrong=old.selected[0].model_copy(update={"context_sha256":"9"*64})
        t=t.model_copy(update={"analogues":(old.model_copy(update={"selected":(wrong,)}),*t.analogues[1:])})
        self.assertIn("NO_EXACT_PRIOR_COMPARABLES",pre(m,t,r).reasons)

    def test_analogue_counterexample_preregistration_and_duplicate(self):
        _,t,_=fixture()
        a=t.analogues[0]
        for bad in (a.model_copy(update={"selected":a.selected*2}),
                    a.model_copy(update={"rule_fixed_at":a.outcomes_consulted_at})):
            with self.assertRaises(ValueError):
                AnalogueSet.model_validate_json(bad.model_dump_json())
        self.assertTrue(a.selected[0].counterexample)

    def test_target_identity_number_and_hash_mismatch(self):
        m,t,r=fixture()
        c=t.cells[0]
        with self.assertRaisesRegex(ValueError,"CELL_IDENTITY_MISMATCH"):
            check_target(t.model_copy(update={"cells":(c.model_copy(update={"horse_id":"WRONG"}),*t.cells[1:])}))
        with self.assertRaisesRegex(ValueError,"TARGET_ROSTER_DUPLICATE"):
            check_target(t.model_copy(update={"roster":(t.roster[0],*t.roster)}))
        a=pre(m,t.model_copy(update={"matrix_sha256":"9"*64}),r)
        self.assertIn("TARGET_MATRIX_OR_ROSTER_MISMATCH",a.reasons)

    def test_target_late_source_or_unbound_payload_rejected(self):
        _,t,_=fixture()
        source=t.designation_source
        for s,reason in (
          (source.model_copy(update={"captured_at":T+timedelta(seconds=1)}),"TARGET_UNVERIFIED_OR_LATE_SOURCE"),
          (source.model_copy(update={"payload_sha256":"9"*64}),"SOURCE_NOT_BOUND_TO_RECEIPT"),
          (source.model_copy(update={"kind":"SYNTHETIC_TEST"}),"TARGET_UNVERIFIED_OR_LATE_SOURCE")):
            with self.assertRaisesRegex(ValueError,reason):
                check_target(t.model_copy(update={"designation_source":s}))

    def test_context_value_contradiction_and_missing_fact(self):
        m,t,r=fixture()
        with self.assertRaisesRegex(ValueError,"CONTEXT_FACTS_INCOMPLETE"):
            check_target(t.model_copy(update={"context_facts":t.context_facts[:-1]}))
        f=t.context_facts[0]
        with self.assertRaisesRegex(ValueError,"CONTEXT_FACT_UNIT_QUALITY_MISMATCH"):
            check_target(t.model_copy(update={"context_facts":(f.model_copy(update={"unit":"kg"}),*t.context_facts[1:])}))
        cells=tuple(c.model_copy(update={"value":2100}) if c.factor=="distance_m" else c for c in m.cells)
        changed=m.model_copy(update={"cells":cells})
        self.assertIn("TARGET_CONTEXT_CELL_CONTRADICTION",pre(changed,t,r).reasons)

    def test_proof_unit_or_value_mismatch(self):
        m,t,r=fixture()
        c=next(c for c in t.cells if c.factor.name=="age")
        bad=c.model_copy(update={"factor":c.factor.model_copy(update={"unit":"kg"})})
        cs=tuple(bad if x==c else x for x in t.cells)
        self.assertIn("FACTOR_VALUE_UNIT_OR_PROOF_MISMATCH",pre(m,t.model_copy(update={"cells":cs}),r).reasons)

    def test_missing_essential_factor_abstains_without_imputation(self):
        m,t,r=fixture()
        c=next(c for c in m.cells if c.factor=="course_fit")
        missing=FactorCell(number=c.number,factor=c.factor,factor_version=1,status="MISSING",missing_reason="UNVERIFIED")
        mm=m.model_copy(update={"cells":tuple(missing if x==c else x for x in m.cells)})
        result=pre(mm,t,r)
        self.assertIn("REQUIRED_FACTOR_MISSING",result.reasons)
        self.assertIn("course_fit:MISSING",dict(result.missing_by_runner)[c.number])

    def test_unlearned_market_factor_and_wrong_family_rejected(self):
        r=learnt()
        tr=r.transformations[0]
        for name,unit in (("odds","ratio"),("shoeing","category")):
            bad=tr.model_copy(update={"factor":FactorRef(name=name,version=1,unit=unit),
                                      "output_unit":unit})
            with self.assertRaisesRegex(ValueError,"FACTOR_NOT_REGISTERED_FOR_CONTEXT_OR_UNIT"):
                check_registry(r.model_copy(update={"transformations":(bad,*r.transformations[1:])}))

    def test_duplicate_or_reversed_interaction_rejected(self):
        r=learnt()
        s=r.scenarios[0]
        term=s.score_terms[-1]
        bad=term.model_copy(update={"name":"duplicate","transforms":tuple(reversed(term.transforms))})
        with self.assertRaisesRegex(ValueError,"DUPLICATE_OR_UNBOUND_TERM"):
            check_registry(r.model_copy(update={"scenarios":(s.model_copy(update={"score_terms":(*s.score_terms,bad)}),)}))

    def test_unsupported_obstacle_scenario_selection(self):
        r=learnt()
        with self.assertRaisesRegex(ValueError,"SCENARIO_CONTEXT_MISMATCH"):
            check_registry(r.model_copy(update={"scenarios":(r.scenarios[0].model_copy(update={"mechanism":"OBSTACLES"}),)}))

    def test_support_calibration_chronology_and_uncertainty(self):
        r=learnt()
        with self.assertRaisesRegex(ValueError,"INSUFFICIENT_OR_INCONSISTENT_SUPPORT"):
            check_registry(r.model_copy(update={"support_policy":r.support_policy.model_copy(update={"min_training_races":100})}))
        with self.assertRaisesRegex(ValueError,"INSUFFICIENT_TARGET_CALIBRATION_SUPPORT"):
            check_registry(r.model_copy(update={"support_policy":r.support_policy.model_copy(update={"min_target_calibration_races":100})}))
        with self.assertRaises(ValueError):
            check_registry(r.model_copy(update={"calibration":r.calibration.model_copy(update={"population":"ORDINARY_AUXILIARY"})}))
        with self.assertRaisesRegex(ValueError,"REGISTRY_CHRONOLOGY"):
            check_registry(r.model_copy(update={"published_at":T-timedelta(days=31)}))
        e=r.scenarios[0].weight
        with self.assertRaisesRegex(ValueError,"INVALID_PARAMETER_INTERVAL"):
            Estimate.model_validate_json(e.model_copy(update={"lower":1.1}).model_dump_json())

    def test_new_registry_after_cutoff_or_unbound_pin_artifact(self):
        m,t,r=fixture()
        late=r.model_copy(update={"published_at":T+timedelta(seconds=1)})
        self.assertIn("REGISTRY_AFTER_CUTOFF",pre(m,t,late).reasons)
        self.assertIn("TARGET_REGISTRY_ARTIFACT_BINDING_MISMATCH",pre(m,t,late).reasons)
        self.assertIn("TARGET_REGISTRY_ARTIFACT_BINDING_MISMATCH",
                      pre(m,t.model_copy(update={"calibration_artifact_sha256":"9"*64}),r).reasons)
        a=preflight_learned(m,target=t,registry=r,expected_base_engine_sha="9"*40)
        self.assertIn("BASE_ENGINE_MISMATCH_OR_UNKNOWN",a.reasons)

    def test_outside_numeric_and_categorical_support_abstention(self):
        r=learnt()
        for index,changes in ((0,{"numeric_max":0.}),(1,{"category":"OTHER","supported_categories":("OTHER",)})):
            transforms=list(r.transformations)
            transforms[index]=transforms[index].model_copy(update=changes)
            changed=check_registry(r.model_copy(update={"transformations":tuple(transforms)}))
            m,t,_=fixture(changed)
            self.assertIn("FACTOR_OUT_OF_LEARNED_SUPPORT",pre(m,t,changed).reasons)

    def test_schema_version_and_duplicate_json_keys(self):
        r=learnt()
        self.assertEqual(parse_learned_wire(r.model_dump_json(),expected=r.schema_version),r)
        with self.assertRaisesRegex(ValueError,"LEARNED_CONTRACT_VERSION_MISMATCH"):
            parse_learned_wire(r.model_dump_json(),expected="unknown")
        with self.assertRaisesRegex(ValueError,"DUPLICATE_JSON_KEY"):
            parse_learned_wire('{"schema_version":"x","schema_version":"x"}',expected=r.schema_version)

    def test_pairwise_logit_not_relabelled_latent_or_hypothesis_as_event(self):
        r=learnt()
        with self.assertRaises(ValueError):
            check_registry(r.model_copy(update={"score_link":"PAIRWISE_LOGIT"}))
        s=r.scenarios[0].model_copy(update={"evidence_kind":"HYPOTHESIS"})
        with self.assertRaises(ValueError):
            check_registry(r.model_copy(update={"scenarios":(s,)}))

    def test_note50_equal_mean_gap_not_equal_density(self):
        a=(0.,100.,200.,300.,400.,500.,600.)
        b=(0.,1.,2.,3.,400.,500.,600.)
        pa,pb=descriptive_gap_profile(a),descriptive_gap_profile(b)
        self.assertEqual(sum(pa)/len(pa),sum(pb)/len(pb))
        self.assertEqual(pa[4],pb[4])
        self.assertNotEqual(pa,pb)


if __name__=="__main__":
    unittest.main()
