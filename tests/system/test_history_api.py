from apps.api.db.models import HistoryExportAsset, HistoryExportJob


def test_history_export_models_are_registered() -> None:
    assert HistoryExportJob.__tablename__ == "history_export_jobs"
    assert HistoryExportAsset.__tablename__ == "history_export_assets"
