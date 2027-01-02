import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from pydantic import ValidationError

from app.extension_contracts import (FactorSpec, FactorCell, FactorMatrixV1, Provenance,
    SourceBatchV1, ResearchSelectionV1, ManualPreviewV1, build_factor_matrix,
    prepare_manual_preview, parse_wire)


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.cutoff = datetime(2027, 1, 2, 13, tzinfo=timezone.utc)
        self.source = Provenance(provider="synthetic", provider_version=1, kind="SYNTHETIC_TEST",
            reference="fixture-only", payload_sha256="a"*64,
            available_at=self.cutoff-timedelta(hours=1), captured_at=self.cutoff)
        self.spec = FactorSpec(name="sporting.class", version=1, value_type="NUMBER")
        self.cell = FactorCell(number=1, factor=self.spec.name, factor_version=1,
                               status="OBSERVED", value=0, source=self.source)

    def batch(self, *cells):
        return SourceBatchV1(race_id="2027-01-02/R1/C4",provider="synthetic", provider_version=1, cells=cells)

    def matrix(self, specs=None, batches=None, **kwargs):
        args = dict(race_id="2027-01-02/R1/C4", as_of=self.cutoff,
                    scheduled_start=self.cutoff+timedelta(minutes=30), population="QUINTE_PLUS",
                    roster=(1,2), specs=specs or (self.spec,),
                    batches=(self.batch(self.cell),) if batches is None else batches)
        args.update(kwargs)
        return build_factor_matrix(**args)

    def test_extension_and_json_roundtrip(self):
        first = self.matrix()
        additional = FactorSpec(name="sporting.new_fixture", version=1, value_type="CATEGORY")
        source2 = Provenance(**dict(self.source.model_dump(),provider="another",provider_version=2))
        cell2 = FactorCell(number=2,factor=additional.name,factor_version=1,
                           status="OBSERVED",value="fixture-category",source=source2)
        second = self.matrix((self.spec,additional),
                             (self.batch(self.cell),SourceBatchV1(race_id="2027-01-02/R1/C4",provider="another",provider_version=2,cells=(cell2,))))
        self.assertEqual(len(first.cells),2)
        self.assertEqual(len(second.cells),4)
        self.assertEqual(first.cells[0].value,0)
        self.assertIsNone(first.cells[1].value)
        self.assertEqual(first.cells[1].missing_reason,"NOT_PROVIDED")
        self.assertEqual(FactorMatrixV1.model_validate_json(second.model_dump_json()),second)

    def test_missing_not_zero_and_reject_lying_status(self):
        with self.assertRaises(ValidationError):
            FactorCell(number=1,factor="f",factor_version=1,status="MISSING",value=0,missing_reason="UNVERIFIED")
        with self.assertRaises(ValidationError):
            FactorCell(number=1,factor="f",factor_version=1,status="OBSERVED",value=1)
        with self.assertRaises(ValidationError):
            FactorCell(number=1,factor="f",factor_version=1,status="OBSERVED",value=float("nan"),source=self.source)

    def test_time_and_source_gates(self):
        late=Provenance(**dict(self.source.model_dump(),captured_at=self.cutoff+timedelta(seconds=1)))
        cell=FactorCell(**dict(self.cell.model_dump(),source=late))
        with self.assertRaises(ValidationError): self.matrix(batches=(self.batch(cell),))
        with self.assertRaises(ValidationError): self.matrix(scheduled_start=self.cutoff)
        with self.assertRaises(ValidationError):
            SourceBatchV1(race_id="2027-01-02/R1/C4",provider="other",provider_version=1,cells=(self.cell,))
        with self.assertRaises(ValidationError):
            Provenance(**dict(self.source.model_dump(),available_at=self.cutoff+timedelta(seconds=1)))

    def test_duplicate_wrong_type_and_unknown_factor_rejected(self):
        with self.assertRaises(ValueError): self.matrix(batches=(self.batch(self.cell),self.batch(self.cell)))
        with self.assertRaises(ValidationError):
            self.matrix(specs=(FactorSpec(name=self.spec.name,version=1,value_type="BOOLEAN"),))
        with self.assertRaises(ValidationError):
            self.matrix(batches=(self.batch(FactorCell(**dict(self.cell.model_dump(),factor="not_registered",source=self.source))),))
        with self.assertRaises(ValidationError):
            self.matrix(roster=(1,1))

    def test_wire_schema_and_immutable_matrix(self):
        m=self.matrix()
        with self.assertRaises(ValidationError):
            FactorMatrixV1.model_validate(dict(m.model_dump(),schema_version="cpk5.factor-matrix.v2"))
        with self.assertRaises(ValidationError):
            FactorMatrixV1.model_validate(dict(m.model_dump(),cells=()))
        with self.assertRaises(ValidationError):
            m.population="ORDINARY"
        self.assertEqual(parse_wire(m.model_dump_json(),expected="cpk5.factor-matrix.v1"),m)
        import json
        raw=json.loads(m.model_dump_json())
        raw.pop("schema_version")
        with self.assertRaises(ValueError):
            parse_wire(json.dumps(raw),expected="cpk5.factor-matrix.v1")
        with self.assertRaises(ValueError):
            parse_wire('{"schema_version":"cpk5.factor-matrix.v1","schema_version":"cpk5.factor-matrix.v1"}',
                       expected="cpk5.factor-matrix.v1")
        with self.assertRaises(ValueError):
            parse_wire(m.model_dump_json(),expected="cpk5.source-batch.v1")
        with self.assertRaises(ValueError):
            self.matrix(batches=(SourceBatchV1(race_id="2027-01-03/R1/C4",provider="synthetic",provider_version=1,cells=(self.cell,)),))


    def test_candidate_preview_has_no_financial_action(self):
        args=dict(race_id="2027-01-02/R1/C4",status="RESEARCH_CANDIDATE",forecast_sha256="b"*64,
                  model_version="research-1",roster=(1,2,3,4,5,6),numbers=(1,2,3,4,5))
        with patch("socket.socket",side_effect=AssertionError("network forbidden")):
            result=prepare_manual_preview(ResearchSelectionV1(**args))
        self.assertFalse(result.submission_supported)
        self.assertEqual(result.status,"MANUAL_REVIEW_REQUIRED")
        self.assertEqual(ManualPreviewV1.model_validate_json(result.model_dump_json()),result)
        with self.assertRaises(ValidationError):
            ResearchSelectionV1(**dict(args,numbers=(1,2,3,4,5,6)))
        with self.assertRaises(ValidationError):
            ResearchSelectionV1(**dict(args,numbers=(1,7)))
        with self.assertRaises(ValidationError):
            prepare_manual_preview(ResearchSelectionV1(**dict(args,status="ABSTAIN",numbers=())))
        with self.assertRaises(ValidationError):
            ManualPreviewV1.model_validate(dict(result.model_dump(),submission_supported=True))
        with self.assertRaises(ValidationError):
            ManualPreviewV1.model_validate(dict(result.model_dump(),stake=10))


if __name__ == "__main__":
    unittest.main()
