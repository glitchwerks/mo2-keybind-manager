"""Resolve declared MCM keymaps only from independently proven properties."""

import unittest

from keybind_manager.parsers import mcm_saved
from keybind_manager.parsers.mcm_common import SavedValueSource
from keybind_manager.parsers.save_keys import MemberIssue, MemberQuery

from .test_papyrus_members import FORM, OTHER_FORM, example_save, papyrus_save


def source(**changes):
    return SavedValueSource(
        **{
            "source_type": "PropertyValueInt",
            "source_form": "Example.esp|000D6A",
            "script_name": "Leaf",
            "property_name": "Key",
            "reset_value": 34,
            "declaration_path": ("pages", 0, "content", 0),
            **changes,
        }
    )


def proof(**changes):
    return mcm_saved.ProvenProperty(
        **{
            "plugin": "Example.esp",
            "local": 0xD6A,
            "attached_script": "Leaf",
            "declaring_script": "Base",
            "property_name": "Key",
            "serialized_member": "::Key_var",
            "value_type": "Int",
            **changes,
        }
    )


def save():
    result = example_save()
    result.plugins = {b"example.esp": 0x01000000, b"example.esl": 0xFE002000}
    return result


class TestMcmSavedProperty(unittest.TestCase):
    def test_explicit_identity_reads_inherited_member_not_reset_or_child(self):
        result = mcm_saved.read_saved_value(
            save(), source(source_form="eXaMpLe.EsP|d6a", script_name="leaf"), proof()
        )
        self.assertEqual(result.value, 21)
        self.assertEqual(result.reset_value, 34)
        self.assertEqual(result.query, MemberQuery(FORM, "Leaf", "Base", "::Key_var"))
        self.assertFalse(result.unbound)
        self.assertIsNone(result.reason)

    def test_implicit_attachment_needs_proof_and_respects_light_form(self):
        implicit = source(source_form=None, script_name=None)
        unresolved = mcm_saved.read_saved_value(save(), implicit, None)
        self.assertEqual(unresolved.reason, mcm_saved.SavedPropertyIssue.MISSING_PROOF)
        self.assertIsNone(unresolved.value)
        self.assertEqual(unresolved.reset_value, 34)
        result = mcm_saved.read_saved_value(
            save(), implicit, proof(plugin="Example.esl", local=0x800, declaring_script="Leaf")
        )
        self.assertEqual(result.query.form, OTHER_FORM)
        self.assertEqual(result.value, 13)

    def test_malformed_explicit_locator_is_not_an_implicit_attachment(self):
        for field, change in (
            ("sourceForm", {"source_form": None}),
            ("scriptName", {"script_name": None}),
            ("propertyName", {"property_name": None}),
        ):
            with self.subTest(field=field):
                declaration = source(invalid_locator_fields=(field,), **change)
                result = mcm_saved.read_saved_value(save(), declaration, proof())
                self.assertEqual(result.reason, mcm_saved.SavedPropertyIssue.INVALID_LOCATOR)
                self.assertIn(field, result.detail)
                self.assertIsNone(result.query)
                self.assertIsNone(result.value)

    def test_explicit_form_or_script_disagreement_is_unresolved(self):
        cases = [
            (
                source(source_form="Other.esp|D6A"),
                mcm_saved.SavedPropertyIssue.SOURCE_FORM_MISMATCH,
            ),
            (
                source(source_form="Example.esp|D6B"),
                mcm_saved.SavedPropertyIssue.SOURCE_FORM_MISMATCH,
            ),
            (source(script_name="Separate"), mcm_saved.SavedPropertyIssue.SCRIPT_MISMATCH),
            (source(property_name="DifferentKey"), mcm_saved.SavedPropertyIssue.PROPERTY_MISMATCH),
            (source(property_name=None), mcm_saved.SavedPropertyIssue.PROPERTY_MISMATCH),
        ]
        for declaration, reason in cases:
            with self.subTest(declaration=declaration):
                result = mcm_saved.read_saved_value(save(), declaration, proof())
                self.assertEqual(result.reason, reason)
                self.assertIsNone(result.value)
                self.assertIsNone(result.query)

    def test_invalid_explicit_form_and_local_ranges_cannot_alias_save_ids(self):
        for malformed in ("Example.esp", "Example.esp|0", "Example.esp|GG", "Example.esp|D6A|1"):
            with self.subTest(malformed=malformed):
                result = mcm_saved.read_saved_value(save(), source(source_form=malformed), proof())
                self.assertEqual(result.reason, mcm_saved.SavedPropertyIssue.INVALID_FORM)
        for locator in (
            proof(local=-1),
            proof(local=0),
            proof(local=True),
            proof(local=0x01000000),
            proof(plugin="Example.esl", local=0x1800),
            proof(plugin="../Example.esp"),
        ):
            with self.subTest(locator=locator):
                result = mcm_saved.read_saved_value(save(), source(source_form=None), locator)
                self.assertIsNone(result.value)
                self.assertEqual(result.reason, mcm_saved.SavedPropertyIssue.INVALID_FORM)

    def test_unproven_type_or_backing_member_never_uses_numeric_value(self):
        for locator in (
            proof(value_type="Float"),
            proof(value_type="Bool"),
            proof(serialized_member="MiddleKey"),
            proof(serialized_member="::Other_var"),
            proof(declaring_script=""),
        ):
            with self.subTest(locator=locator):
                result = mcm_saved.read_saved_value(save(), source(), locator)
                self.assertEqual(result.reason, mcm_saved.SavedPropertyIssue.INVALID_PROOF)
                self.assertIsNone(result.query)
                self.assertIsNone(result.value)
        for source_type in ("GlobalValue", "PropertyValueFloat", "PropertyValueBool", "ModSetting"):
            result = mcm_saved.read_saved_value(save(), source(source_type=source_type), proof())
            self.assertEqual(result.reason, mcm_saved.SavedPropertyIssue.UNSUPPORTED_SOURCE)
            self.assertIsNone(result.value)

    def test_legacy_property_source_can_use_independently_typed_int(self):
        result = mcm_saved.read_saved_value(save(), source(source_type="PropertyValue"), proof())
        self.assertEqual(result.value, 21)
        self.assertIsNone(result.reason)

    def test_unbound_and_supported_key_values_keep_reset_separate(self):
        for value in (-1, 0, 265, 281, 777, 255):
            with self.subTest(value=value):
                saved = papyrus_save(
                    [("Leaf", "", [("::Key_var", "Int")])],
                    [(10, "Leaf", 1)],
                    [(10, [(3, value)])],
                )
                saved.plugins = {b"example.esp": 0x01000000}
                result = mcm_saved.read_saved_value(
                    saved, source(reset_value=40), proof(declaring_script="Leaf")
                )
                self.assertEqual(result.reset_value, 40)
                if value in (-1, 0, 265, 281):
                    self.assertEqual(result.value, value)
                    self.assertEqual(result.unbound, value <= 0)
                    self.assertIsNone(result.reason)
                else:
                    self.assertEqual(result.reason, mcm_saved.SavedPropertyIssue.INVALID_CODE)
                    self.assertIsNone(result.value)

    def test_unresolved_saved_member_and_missing_plugin_propagate_without_default(self):
        diagnostic = mcm_saved.read_saved_value(
            save(),
            source(property_name="Absent"),
            proof(property_name="Absent", serialized_member="::Absent_var"),
        )
        self.assertEqual(diagnostic.reason, MemberIssue.MISSING_MEMBER)
        self.assertEqual(diagnostic.reset_value, 34)
        self.assertIsNone(diagnostic.value)
        other = mcm_saved.read_saved_value(
            save(), source(source_form=None), proof(plugin="Missing.esp")
        )
        self.assertEqual(other.reason, mcm_saved.SavedPropertyIssue.INVALID_FORM)
        self.assertIsNone(other.value)
