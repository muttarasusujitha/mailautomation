# Python unit-converter assessment pack v1

This pack is based on the “Numbers, Strings and Type Conversion” unit-converter lab in `app/datasets_levels/python.json`. The source lab gives example conversions but leaves the command-line input/output contract open, so this pack states that contract explicitly before assigning automatic marks.

## Contract

- Submit `converter.py`.
- Read one line: `<number> <unit>`.
- Convert `km ↔ mi` and `kg ↔ lb` using standard conversion factors.
- Print only `<value rounded to two decimals> <target-unit>`.
- Invalid numeric input and unsupported units must exit non-zero, show an error, and avoid a Python traceback.

## Checks and weights

| ID | Check | Points |
| --- | --- | ---: |
| case-1 | 10 km → 6.21 mi | 2 |
| case-2 | 2.5 kg → 5.51 lb | 2 |
| case-3 | 10 mi → 16.09 km | 1 |
| case-4 | 5 lb → 2.27 kg | 1 |
| case-5 | 0 km → 0.00 mi | 1 |
| case-6 | Reject `ten km` without traceback | 1 |
| case-7 | Reject unsupported unit `m` without traceback | 1 |

The expected total is **9/9** for `samples/correct`, **4/9** for `samples/partial`, and **0/9** for `samples/incorrect`. These are calibration examples authored for this pack, not historical trainer grades.

## Use in Trainer Portal

Open a course's Assessments view and click **Load Python unit-converter pack**. This fills the question prompt, Python entry point, grader script, and seven scored checks. Review them, click **Add question**, and publish only when the isolated Python runtime is available.

The grader uses only Python's standard library, starts a fresh submission process per check, and compares behavior rather than source-code keywords. It is a starter pack for this defined task; it does not validate every possible converter interface or replace task-specific test design for other technologies.

## Calibrate locally

From the repository root, run:

```powershell
python -m unittest discover -s microservices/services/trainer-service/app/assessment_testpacks/python_unit_converter -p test_grade.py -v
```

The calibration examples are synthetic reference submissions. They verify the pack's known full, partial, and zero-score outcomes; they are not trainer-labeled student submissions.
