"""Owned-file identity accepts multiple hosts while refusing guessed bindings."""
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"paper-studio"))
from paper_studio.pptx.windows import application_process_identity
from paper_studio.pptx.process_identity import ProcessBindingError


class ProcessIdentityTests(unittest.TestCase):
    def setUp(self):
        self.app = SimpleNamespace(Path="/office")
        self.deck = Path("/private/job/deck.pptx")
        self.good = {"process_id":4400,"process_start_filetime":123,"windows_session_id":1,
                     "executable":"/office/POWERPNT.EXE"}
        self.other = {**self.good,"process_id":5500,"process_start_filetime":321}
        self.holder = {k:self.good[k] for k in ("process_id","process_start_filetime","windows_session_id")}

    def bind(self, candidates, holders=None, error=None):
        with patch("paper_studio.pptx.windows._powerpoint_process_candidates",return_value=candidates):
            with patch("paper_studio.pptx.windows.owned_resource_processes",
                       return_value={"resources":["deck.pptx"],"processes":holders or []},side_effect=error):
                return application_process_identity(self.app,1,self.deck)

    def test_multiple_hosts_bind_only_the_verified_owned_file_holder(self):
        value=self.bind([self.good,self.other],[self.holder])
        self.assertEqual(value["process_id"],4400)
        self.assertEqual(value["binding_status"],"owned_file_restart_manager")
        self.assertEqual(value["diagnostics"]["powerpoint_candidate_process_ids"],[4400,5500])

    def test_process_reuse_or_different_session_does_not_bind(self):
        for change in ({"process_start_filetime":555},{"windows_session_id":2}):
            with self.subTest(change=change):
                with self.assertRaises(ProcessBindingError):
                    self.bind([self.good,self.other],[{**self.holder,**change}])

    def test_unavailable_resource_query_allows_only_verified_unique_fallback(self):
        value=self.bind([self.good],error=OSError(50,"resource query unsupported"))
        self.assertEqual(value["binding_status"],"unique_executable_in_verified_session")
        self.assertEqual(value["diagnostics"]["resource_query"]["status"],"unavailable")
        with self.assertRaises(ProcessBindingError) as error:
            self.bind([self.good,self.other],error=OSError(50,"resource query unsupported"))
        self.assertEqual(error.exception.details["resource_query"]["errno"],50)

    def test_missing_ambiguous_or_different_executable_is_a_recorded_failure(self):
        for candidates,holders in (([],[]),([self.good,self.other],[self.holder,{k:self.other[k] for k in self.holder}]),
                                    ([{**self.good,"executable":"/elsewhere/POWERPNT.EXE"}],[self.holder])):
            with self.subTest(candidates=candidates):
                with self.assertRaisesRegex(ProcessBindingError,"Cannot bind owned"):
                    self.bind(candidates,holders)

if __name__ == "__main__":
    unittest.main()
