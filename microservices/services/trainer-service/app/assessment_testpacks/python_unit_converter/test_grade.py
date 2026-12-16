import importlib.util
from pathlib import Path
import unittest


PACK_DIR = Path(__file__).parent
SPEC = importlib.util.spec_from_file_location("unit_converter_grader", PACK_DIR / "grade.py")
GRADER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GRADER)


class UnitConverterPackCalibration(unittest.TestCase):
    def grade_sample(self, name):
        sample_dir = PACK_DIR / "samples" / name
        results = GRADER.grade(sample_dir)
        points = {f"case-{index}": value for index, value in enumerate((2, 2, 1, 1, 1, 1, 1), 1)}
        return sum(points[row["case_id"]] for row in results if row["passed"]), results

    def test_reference_solution_scores_full_marks(self):
        score, _ = self.grade_sample("correct")
        self.assertEqual(score, 9)

    def test_partial_solution_gets_only_passed_behavior_points(self):
        score, results = self.grade_sample("partial")
        self.assertEqual(score, 4)
        self.assertEqual([row["passed"] for row in results], [True, True, False, False, False, False, False])

    def test_incorrect_solution_gets_no_points(self):
        score, _ = self.grade_sample("incorrect")
        self.assertEqual(score, 0)


if __name__ == "__main__":
    unittest.main()
