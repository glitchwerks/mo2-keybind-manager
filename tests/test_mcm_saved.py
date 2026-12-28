"""Resolve declared MCM keymaps only from independently proven properties."""

import unittest
from unittest.mock import Mock

from keybind_manager.parsers import mcm_saved
from keybind_manager.parsers.mcm_common import SRC_SAVE, KeymapControl, McmMod, SavedValueSource
from keybind_manager.parsers.pex import Operand, PexField, PexObject, PexProperty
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


def script_object(name, parent="", property_name=""):
    properties = ()
    fields = ()
    if property_name:
        member = f"::{property_name}_var"
        properties = (PexProperty(property_name, "Int", 7, member),)
        fields = (PexField(member, "Int", Operand("int", 0)),)
    return PexObject(name, parent, "", fields, properties, (), ())


def inventory(*objects):
    result = Mock()
    lookup = {obj.name.casefold(): obj for obj in objects}
    result.find_object.side_effect = lambda script: lookup.get(script.casefold())
    return result


def mod(*sources, folder="Example"):
    return McmMod(
        folder,
        "Config owner",
        f"MCM/Config/{folder}/config.json",
        [KeymapControl("", "Action", SRC_SAVE, 3, declaration) for declaration in sources],
    )


class TestMcmSavedRecovery(unittest.TestCase):
    def test_explicit_globals_require_finite_integral_saved_keycodes(self):
        declaration = source(source_type="GlobalValue", script_name=None, property_name=None)
        example = mod(declaration)
        for raw, expected in (
            (38.0, 38),
            (0.0, 0),
            (-1.0, -1),
            (38.5, None),
            (888.0, None),
            (float("nan"), None),
        ):
            with self.subTest(raw=raw):
                saved = save()
                saved.globals = {FORM: raw}
                (item,) = mcm_saved.recover_mcm_saved(None, inventory(), [example], saved)
                self.assertIs(item.mod, example)
                self.assertIs(item.control, example.keymaps[0])
                self.assertEqual(item.form, FORM)
                self.assertEqual(item.value, expected)
                self.assertEqual(item.reason is None, expected is not None)
        saved.globals = {}
        (item,) = mcm_saved.recover_mcm_saved(None, inventory(), [example], saved)
        self.assertIn("absent", item.reason)
        saved.globals = {FORM: 38.0}
        global_item, property_item = mcm_saved.recover_mcm_saved(
            None, None, [mod(declaration, source())], saved
        )
        self.assertEqual(global_item.value, 38)
        self.assertIsNone(property_item.value)
        self.assertIn("inventory unavailable", property_item.reason)

    def test_explicit_property_requires_exact_attachment_and_declaring_class(self):
        pex = inventory(
            script_object("Base", property_name="Key"),
            script_object("Middle", "Base"),
            script_object("Leaf", "Middle"),
        )
        example = mod(source(), source(script_name=None), source(script_name="Absent"))
        good, ambiguous, missing = mcm_saved.recover_mcm_saved(None, pex, [example], save())
        self.assertEqual(good.value, 21)
        self.assertEqual(good.query, MemberQuery(FORM, "Leaf", "Base", "::Key_var"))
        self.assertIn("example.esp|000D6A", good.locator)
        self.assertIsNone(good.reason)
        for item in (ambiguous, missing):
            self.assertIsNone(item.value)
            self.assertIn("unique saved script attachment", item.reason)
        saved = papyrus_save(
            [("Leaf", "", [("::Key_var", "Int")])],
            [(10, "Leaf", 1)],
            [(10, [(3, 25)])],
        )
        saved.plugins = {b"example.esp": 0x01000000}
        (item,) = mcm_saved.recover_mcm_saved(
            None,
            inventory(script_object("Leaf", property_name="Key")),
            [mod(source(script_name=None))],
            saved,
        )
        self.assertEqual(item.value, 25)

    def test_implicit_config_uses_exact_origin_plugin_stem_and_class(self):
        saved = papyrus_save(
            [
                ("MCM_ConfigBase", "", []),
                ("ConfigScript", "MCM_ConfigBase", [("::Key_var", "Int")]),
                ("Unrelated", "", [("::Key_var", "Int")]),
            ],
            [(10, "ConfigScript", 1), (20, "ConfigScript", 2), (30, "Unrelated", 1)],
            [(10, [(3, 38)]), (20, [(3, 39)]), (30, [(3, 99)])],
        )
        saved.plugins = {b"example.esp": 0x01000000, b"other.esl": 0xFE002000}
        pex = inventory(
            script_object("MCM_ConfigBase"), script_object("ConfigScript", "MCM_ConfigBase", "Key")
        )
        declaration = source(source_form=None, script_name=None)
        example = mod(declaration, folder="EXAMPLE")
        (item,) = mcm_saved.recover_mcm_saved(None, pex, [example], saved)
        self.assertEqual(item.value, 38)
        self.assertEqual(item.query, MemberQuery(FORM, "ConfigScript", "ConfigScript", "::Key_var"))
        other = mod(declaration, folder="other")
        (item,) = mcm_saved.recover_mcm_saved(None, pex, [other], saved)
        self.assertEqual(item.form, OTHER_FORM)
        self.assertEqual(item.value, 39)
        absent = mod(declaration, folder="Config owner")
        (item,) = mcm_saved.recover_mcm_saved(None, pex, [absent], saved)
        self.assertIsNone(item.value)
        self.assertIn("exact plugin stem", item.reason)
        # A stale saved MCM hierarchy cannot establish the winning declaration.
        pex = inventory(script_object("ConfigScript", "", "Key"))
        (item,) = mcm_saved.recover_mcm_saved(None, pex, [example], saved)
        self.assertIsNone(item.value)
        self.assertIn("MCM_ConfigBase hierarchy", item.reason)

    def test_ambiguous_implicit_configs_and_unproven_auto_properties_are_unresolved(self):
        definitions = [
            ("MCM_ConfigBase", "", []),
            ("ConfigScript", "MCM_ConfigBase", [("::Key_var", "Int")]),
        ]
        saved = papyrus_save(
            definitions,
            [(10, "ConfigScript", 1), (20, "ConfigScript", 2)],
            [(10, [(3, 38)]), (20, [(3, 39)])],
            forms=(FORM, FORM + 1),
        )
        saved.plugins = {b"example.esp": 0x01000000}
        pex = inventory(
            script_object("MCM_ConfigBase"), script_object("ConfigScript", "MCM_ConfigBase", "Key")
        )
        example = mod(source(source_form=None, script_name=None))
        (item,) = mcm_saved.recover_mcm_saved(None, pex, [example], saved)
        self.assertIsNone(item.value)
        self.assertIn("unique saved MCM config attachment", item.reason)
        explicit = mod(source(script_name="ConfigScript"))
        unaudited = inventory(
            script_object("ConfigScript", "MCM_ConfigBase"), script_object("MCM_ConfigBase")
        )
        (item,) = mcm_saved.recover_mcm_saved(None, unaudited, [explicit], saved)
        self.assertIsNone(item.value)
        self.assertIn("Int auto-property", item.reason)
