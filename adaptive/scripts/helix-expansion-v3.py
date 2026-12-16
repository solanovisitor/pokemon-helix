#!/usr/bin/env python3
"""Run the text revision pipeline with unchanged tactical gameplay gates."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game_agents.expansion_pipeline_v3 import main

if __name__ == "__main__":
    main()
