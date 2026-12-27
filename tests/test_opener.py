"""Opening a file at a line: exact argv per editor, nothing launched."""

import os
import unittest

from keybind_manager.opener import command, find_vscode, open_at

INSTALL = os.path.join("C:", "Users", "me", "AppData", "Local", "Programs", "Microsoft VS Code")
CODE_EXE = os.path.join(INSTALL, "Code.exe")
PATH = os.path.join("H:", "mods", "Some Mod", "SKSE", "Plugins", "A B.ini")


class Recorder:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def __call__(self, argv, **kwargs):
        if self.error:
            raise self.error
        self.calls.append(argv)


def no_which(_name):
    return None


class TestFindVsCode(unittest.TestCase):
    def test_code_on_path_points_at_code_exe_one_folder_up(self):
        found = find_vscode(
            lambda n: os.path.join(INSTALL, "bin", "code.cmd"), lambda p: p == CODE_EXE, env={}
        )
        self.assertEqual(found, CODE_EXE)

    def test_user_install_folder_when_not_on_path(self):
        local = os.path.join("C:", "Users", "me", "AppData", "Local")
        found = find_vscode(no_which, lambda p: p == CODE_EXE, env={"LOCALAPPDATA": local})
        self.assertEqual(found, CODE_EXE)

    def test_system_install_folder(self):
        pf = os.path.join("C:", "Program Files")
        exe = os.path.join(pf, "Microsoft VS Code", "Code.exe")
        found = find_vscode(no_which, lambda p: p == exe, env={"ProgramFiles": pf})
        self.assertEqual(found, exe)

    def test_none_when_missing(self):
        self.assertIsNone(find_vscode(no_which, lambda p: False, env={"LOCALAPPDATA": "x"}))


class TestCommand(unittest.TestCase):
    def test_vscode_goes_to_the_line(self):
        self.assertEqual(
            command(PATH, 12, vscode=CODE_EXE), [CODE_EXE, "-g", f"{os.path.normpath(PATH)}:12"]
        )

    def test_vscode_without_a_line_opens_the_file(self):
        self.assertEqual(command(PATH, None, vscode=CODE_EXE), [CODE_EXE, os.path.normpath(PATH)])

    def test_template_keeps_a_path_with_spaces_and_quotes_as_one_argument(self):
        tricky = os.path.join("H:", "mods", 'Vel"dun & Co', "x.ini")
        argv = command(tricky, 4, 'notepad++.exe -n{line} "{path}"')
        self.assertEqual(argv, ["notepad++.exe", "-n4", os.path.normpath(tricky)])

    def test_template_program_path_with_spaces(self):
        argv = command(PATH, None, '"C:\\Program Files\\Sublime Text\\subl.exe" "{path}:{line}"')
        self.assertEqual(
            argv, ["C:\\Program Files\\Sublime Text\\subl.exe", f"{os.path.normpath(PATH)}:1"]
        )

    def test_no_editor(self):
        self.assertIsNone(command(PATH, 3, "  ", vscode=None))


class TestOpenAt(unittest.TestCase):
    def test_launches_vscode(self):
        run = Recorder()
        done = open_at(
            PATH,
            7,
            which=no_which,
            isfile=lambda p: p == CODE_EXE,
            popen=run,
            env={"LOCALAPPDATA": os.path.join("C:", "Users", "me", "AppData", "Local")},
        )
        self.assertTrue(done.ok)
        self.assertEqual(done.editor, "VS Code")
        self.assertEqual(run.calls, [[CODE_EXE, "-g", f"{os.path.normpath(PATH)}:7"]])

    def test_template_wins_over_vscode(self):
        run = Recorder()
        done = open_at(
            PATH,
            7,
            'notepad++.exe -n{line} "{path}"',
            which=no_which,
            isfile=lambda p: True,
            popen=run,
            env={},
        )
        self.assertEqual(done.editor, "notepad++.exe")
        self.assertEqual(run.calls[0][0], "notepad++.exe")

    def test_no_vscode_means_fall_back(self):
        run = Recorder()
        done = open_at(PATH, 7, which=no_which, isfile=lambda p: False, popen=run, env={})
        self.assertFalse(done.ok)
        self.assertEqual(done.editor, "")
        self.assertEqual(run.calls, [])

    def test_a_malformed_template_falls_back_with_the_reason(self):
        run = Recorder()
        done = open_at(
            PATH, 7, 'ed "{path}', which=no_which, isfile=lambda p: True, popen=run, env={}
        )
        self.assertEqual(
            (done.ok, done.editor, done.error), (False, "editor_command", "No closing quotation")
        )
        self.assertEqual(run.calls, [])

    def test_a_template_that_cannot_start_reports_why(self):
        run = Recorder(FileNotFoundError(2, "No such file"))
        done = open_at(
            PATH, 7, "nope.exe {path}", which=no_which, isfile=lambda p: False, popen=run, env={}
        )
        self.assertFalse(done.ok)
        self.assertEqual((done.editor, done.error), ("nope.exe", "No such file"))


if __name__ == "__main__":
    unittest.main()
