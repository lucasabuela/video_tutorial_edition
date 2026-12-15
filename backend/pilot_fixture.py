"""Which recordings the local pilot may send to the model provider.

By default, only the muted, blurred 7-Zip demonstration. With
`TUTOGEN_PILOT_ACCEPT_ANY_RECORDING=true`, any uploaded recording: set it only when
the authors of every recording uploaded have agreed that its frames are sent to
OpenAI (see docs/decisions/0013-pilot-test-recordings.md).
"""

APPROVED_SHA256 = "84e0067911bc1331345d3549409da70f1c211f8201d6b8ceaeb8e12ab8a04ffa"


def pilot_accepts(sha256: str, accept_any_recording: bool) -> bool:
    return accept_any_recording or sha256 == APPROVED_SHA256
