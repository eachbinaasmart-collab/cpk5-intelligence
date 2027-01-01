"""Separate sporting research modules, no conversion of log odds into P5."""
from app.pmu_sporting_bridge import prepare_pre_race,_course
from app.sporting_foundation import course_context,evidence_report
from app.sporting_effects import as_reviewed,gain_band,fit_effects
from app.sporting_hierarchical import fit_hierarchical_shoeing
from app.quinte_cohort import ORDINARY, QUINTE_PLUS
from app.sporting_factor_evidence import factor_evidence

def research_modules(programme,pre,ordinary_rows,*,as_of,quinte_rows=()):
    """Use declarations reconstructed from four D1 snapshots, not music or odds.

    Call only with authenticated archive snapshots (e.g. reader.read and
    ordinary_archive.restore_training); no public route or implied calibration.
    """
    prepared=prepare_pre_race(programme,pre)
    if not prepared.archived_at<=as_of<prepared.scheduled_start or as_of.utcoffset() is None:
        raise ValueError('Cutoff pré-course invalide.')
    course=_course(programme.payload,prepared.meeting,prepared.race)
    meetings=programme.payload.get('programme',programme.payload)['reunions']
    meeting=next(r for r in meetings if r['numOfficiel']==prepared.meeting)
    context=course_context(course,meeting=meeting)
    rows=[r for r in ordinary_rows if r.quinte_status==ORDINARY]
    target_history=[r for r in quinte_rows if r.quinte_status==QUINTE_PLUS]
    # Separate module failures cannot be silently converted to neutral features.
    def guarded(fn):
        try:return fn()
        except (ValueError,KeyError,TypeError,ArithmeticError):
            return {'status':'ABSTENTION_EVIDENCE_OR_FIT_ERROR'}
    args=dict(target_context=context,target_gain_band=gain_band(course),as_of=as_of,target_race_id=prepared.race_id)
    return {'mode':'RIC_SPORTING_RESEARCH_ONLY','status':'ABSTENTION_UNCALIBRATED','public_p5':None,'selection':None,
        'factor_evidence':guarded(lambda:factor_evidence(prepared,context,gain_band(course),rows+target_history,as_of=as_of)),
        'class_aptitude_graph':guarded(lambda:evidence_report(prepared,course,[as_reviewed(r) for r in rows],as_of=as_of,meeting=meeting)),
        'ferrure_position_strict':guarded(lambda:fit_effects(rows,**args)),
        'ferrure_hierarchical':guarded(lambda:fit_hierarchical_shoeing(rows,**args)),
        'rhythm':{'status':'ABSTENTION_NO_MEASURED_PACE'},
        'iag':{'status':'ABSTENTION_NO_VALIDATED_TIMED_GAPS'},
        'calibration':{'status':'ABSTENTION_RIC_FULL_NOT_CALIBRATED'}}
