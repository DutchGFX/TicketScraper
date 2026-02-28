# Overview

# Setup

- Create a virtual environment
  ```commandline
  python -m venv .venv
  ```
- Activate the environment
  ```
  .\.venv\Scripts\Activate.ps1     # Windows
  ```
- Install the requirements
  ```commandline
  pip install --upgrade setuptools
  pip install -r requirements.txt
  pip install -e .
  playwright install chromium
  ```
