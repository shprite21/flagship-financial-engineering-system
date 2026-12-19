"""Point-in-time disclosure of listing, corrections and allotment, without account authority."""
from datetime import date, datetime, timedelta, timezone


IST = timezone(timedelta(hours=5, minutes=30))


def admission_view(record: dict, at: datetime, *, reconstruction=False) -> dict:
    """Each source is visible after its own date or verified first local receipt."""
    if at.utcoffset() is None:
        raise ValueError("An offset-aware cutoff is required")
    day = at.astimezone(IST).date()

    def available(name):
        published = date.fromisoformat(record["published"][name])
        received = datetime.fromisoformat(record["sources"][name]["captured_utc"])
        if received.utcoffset() is None or received.astimezone(IST).date() < published:
            raise ValueError("Invalid receipt clock")
        return day > published if reconstruction else at >= received

    visible = sorted(name for name in record["published"] if available(name))
    notified = "CML68455" in visible
    corrected = notified and {"CML68469", "CML68472"}.issubset(visible)
    allotted = "allotment" in visible
    effective = day >= date.fromisoformat(record["admission"])
    return dict(
        cutoff=at.isoformat(),
        mode="date_reconstruction" if reconstruction else "local_receipt",
        visible=visible,
        announced_admission=record["admission"] if notified else None,
        record_date=record["record_date"] if notified or allotted else None,
        annexure_isin=record["original_isin"] if notified else None,
        corrected_isin=record["corrected_isin"] if corrected else None,
        allotment=record["allotment"] if allotted else None,
        allotted_units=record["allotted_units"] if allotted else None,
        effective_admission=record["admission"] if corrected and effective else None,
        cash_file_isins={session: isin for session, isin in record["reports"].items()
                         if session in visible},
        account_credit=None,
        sellable_from=None,
    )
