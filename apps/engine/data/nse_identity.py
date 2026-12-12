"""Point-in-time EQ identities for explicitly evidenced sessions only."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import re


IST = timezone(timedelta(hours=5, minutes=30))


def _time(value):
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.utcoffset() is None:
        raise ValueError("Identity evidence needs an offset")
    return instant


@dataclass(frozen=True)
class IdentityObservation:
    security_id: str
    symbol: str
    session: date
    trade_isin: str
    reported_isin: str
    notice_day: date
    notice_capture: datetime
    report_capture: datetime
    notice_hash: str
    report_hash: str


class IdentityBook:
    def __init__(self, rows):
        self._rows = {}
        owners = {}
        for row in rows:
            key = row.symbol, row.session
            if key in self._rows or not row.security_id or row.notice_day >= row.session:
                raise ValueError("Duplicate identity or missing prior notice")
            for isin in (row.trade_isin, row.reported_isin):
                if not re.fullmatch(r"IN[A-Z0-9]{9}[0-9]", isin):
                    raise ValueError("Invalid EQ identifier")
                if owners.setdefault((row.session, isin), row.security_id) != row.security_id:
                    raise ValueError("Conflicting security identities")
            for captured, day, digest in ((row.notice_capture, row.notice_day, row.notice_hash),
                                          (row.report_capture, row.session, row.report_hash)):
                if (captured.utcoffset() is None or captured.astimezone(IST).date() < day
                        or not re.fullmatch("[0-9a-f]{64}", digest)):
                    raise ValueError("Invalid identity receipt")
            self._rows[key] = row

    @classmethod
    def from_audit(cls, audit, formation, changes):
        rows = []
        sources = audit["sources"]
        for event in audit["events"]:
            symbol = event["symbol"]
            old = formation[symbol + ".NS"]
            change = changes[symbol + ".NS"]
            new = change["current"]
            if old != change["formation"] or old == new:
                raise ValueError("Identity does not match formation roster")
            notice = sources[event["listing"]]
            for check in event["checks"]:
                day = check["session"]
                trade = new if day >= event["trade_ex_date"] else old
                reported = new if day >= event["first_new_file_date"] else old
                if (trade, reported, trade != reported) != (
                        check["trade_isin"], check["reported_isin"], check["discrepancy"]):
                    raise ValueError("Unreconciled trade or file identifier")
                report = sources[day]
                rows.append(IdentityObservation(
                    "NSE:EQ:" + old, symbol, date.fromisoformat(day), trade, reported,
                    date.fromisoformat(event["listing_date"]), _time(notice["captured_utc"]),
                    _time(report["captured_utc"]), notice["sha256"], report["sha256"]))
        return cls(rows)

    def resolve(self, symbol, session, at, *, reconstruction=False):
        if at.utcoffset() is None:
            raise ValueError("Identity cutoff needs an offset")
        row = self._rows.get((symbol, session))
        if row is None:
            raise ValueError("No verified identity for this session")
        local_day = at.astimezone(IST).date()
        if local_day < session:
            raise ValueError("Session is in the future")
        # Reconstruction assumes next-day visibility for date-only evidence.
        notice = local_day > row.notice_day if reconstruction else at >= row.notice_capture
        report = local_day > session if reconstruction else at >= row.report_capture
        return dict(session=str(session), security_id=row.security_id if notice else None,
                    trade_isin=row.trade_isin if notice else None,
                    reported_isin=row.reported_isin if report else None,
                    discrepancy=(row.trade_isin != row.reported_isin) if notice and report else None,
                    notice_hash=row.notice_hash if notice else None, report_hash=row.report_hash if report else None)
