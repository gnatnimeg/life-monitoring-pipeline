# Monthly Life Insurance Monitoring Pipeline

**All data in this repository is synthetic.** No real policyholder or company data is used.

Work in progress. Stages 1-2 (synthetic data, data quality checks) are in place:

```
pip install -r requirements.txt
python src/make_assumptions.py   # builds the illustrative mortality table
python src/generate_data.py      # writes data/raw/policies.csv and events.csv
python src/checks.py --all        # writes data/processed/checks_YYYY-MM.csv
pytest
```

Settings, built-in deviations and inserted data errors are all listed in `config/config.yaml`.
