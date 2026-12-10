"""Domain enumerations for graph nodes and directed dependency edges."""

from enum import Enum


class NodeKind(str, Enum):
    """Category of a node in the unified dependency graph."""

    SOURCE = "source"
    PACKAGE_CLOSURE = "package_closure"
    CONFTEST = "conftest"
    FIXTURE = "fixture"
    TEST_FILE = "test_file"
    TEST_ITEM = "test_item"


class EdgeKind(str, Enum):
    """Relationship kind between a dependency and its dependent."""

    IMPORTS = "imports"
    REEXPORTS = "reexports"
    PACKAGE_INIT = "package_init"
    CONFTEST_PLUGIN = "pytest_plugins"
    CONFTEST_SCOPE = "conftest_scope"
    DEFINES_FIXTURE = "defines_fixture"
    FIXTURE_IMPORTS = "fixture_imports"
    FIXTURE_PARAM = "fixture_param"
    TEST_FIXTURE = "fixture"
    TEST_USEFIXTURES = "usefixtures"
    TEST_AUTOUSE_FIXTURE = "autouse_fixture"
    CONTAINS_TEST = "contains"
    PATCH_TARGET = "patch_target"
