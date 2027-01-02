from pathlib import Path
import importlib.util
spec=importlib.util.spec_from_file_location('audited_annual_qualification',Path(__file__).resolve().parents[1]/'scripts/audited_app_replay/qualify_annual_periods.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def test_archive_cutoff_cannot_become_a_completed_calendar_year():
 assert module.partial('2026-01-02','2026-11-05') is True
 assert module.partial('2026-01-02','2026-12-31') is False

def test_new_year_holiday_and_late_listing_are_honored():
 assert module.partial('2021-01-04','2021-12-31') is False
 assert module.partial('2021-08-02','2021-12-31') is True
