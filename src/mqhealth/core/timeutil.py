import datetime


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (dt.microsecond // 1000)


def iso_from_epoch(seconds):
    return iso(datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc))


def stamp(dt):
    return dt.strftime("%Y%m%dT%H%M%SZ")
