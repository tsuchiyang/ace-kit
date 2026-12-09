"""Evaluate one arm-blind packet. The scorer receives only the normalized project."""

import argparse
import json
from pathlib import Path

from judge import judge

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("packet",type=Path)
parser.add_argument("project",type=Path)
options=parser.parse_args()
payload=json.loads(options.packet.read_bytes())
if options.project.name!=payload["blind_id"]:
    parser.error("snapshot identity differs from the blind packet")
print(json.dumps(judge(payload,options.project),sort_keys=True))
