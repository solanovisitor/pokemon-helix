#!/usr/bin/env python3
"""Versioned reserve/validate/build/verify/candidate CLI for tactical training."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game_agents.expansion_pipeline_v2 import main

if __name__ == "__main__":
    main()
