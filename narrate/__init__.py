"""Narrate - a prototype KPI storytelling engine.

Given a business metric that moved, Narrate:
  1. detect      - checks whether the change is real or just noise
  2. breakdown   - finds where the change is concentrated
  3. find_cause  - searches text (tickets / event logs) for a likely reason
  4. explain     - writes a plain-English story and verifies every number
"""

__version__ = "0.1.0"
