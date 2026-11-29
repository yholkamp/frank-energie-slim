from datetime import timedelta

DOMAIN = "frank_energie_slim"
UPDATE_INTERVAL = timedelta(minutes=5)
HISTORY_INTERVAL = timedelta(hours=1)

AUTH_REQUIRED = "Authentication required"
STATUS_FINAL = "COMPLETE_FINAL"
STATUS_DISCHARGE_CONGESTION = "DISCHARGE_CONGESTION"
