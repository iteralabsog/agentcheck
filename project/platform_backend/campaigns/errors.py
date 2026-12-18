"""Control-flow signal for a caller-requested cancel. It is not a failed repair."""


class CampaignCancelled(Exception):
    pass
