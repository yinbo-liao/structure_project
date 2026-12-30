"""OpenAPI contract smoke tests.

These pin the public contract that the React client depends on: critical paths,
response schemas, auth scheme, and list pagination. A contract regression should
fail CI here rather than as a runtime 500 or a blank screen.
"""
from app.main import app

CRITICAL_PATHS = {
    "/api/v1/login": {"post"},
    "/api/v1/projects": {"get", "post"},
    "/api/v1/projects/{project_id}": {"get", "put", "delete"},
    "/api/v1/structure/master-joint-list": {"get", "post"},
    "/api/v1/structure/material-register": {"get", "post"},
    "/api/v1/structure/fitup-inspection": {"get", "post"},
    "/api/v1/structure/final-inspection": {"get", "post"},
    "/api/v1/structure/ndt-requests": {"get", "post"},
    "/api/v1/structure/ndt-tests": {"get", "post"},
    "/api/v1/structure/ndt-status-records": {"get"},
    "/api/v1/ndt-sync/sync/{project_id}": {"post"},
    "/health": {"get"},
}

# List endpoints supporting offset/limit pagination and additive metadata headers
# (``X-Total-Count``, ``X-Page-Skip``, ``X-Page-Limit``, ``X-Page-Sort``).
PAGINATED_LISTS = [
    "/api/v1/projects",
    "/api/v1/structure/master-joint-list",
    "/api/v1/structure/material-register",
    "/api/v1/structure/fitup-inspection",
    "/api/v1/structure/final-inspection",
    "/api/v1/structure/ndt-requests",
    "/api/v1/structure/ndt-tests",
    "/api/v1/structure/ndt-status-records",
]

EXPECTED_SCHEMAS = {
    "Token",
    "Project",
    "StructureMasterJoint",
    "StructureMaterialRegister",
    "StructureFitUpInspection",
    "StructureFinalInspection",
    "StructureNDTRequest",
    "StructureNDTStatusRecord",
    "NDTTest",
}


def _spec():
    return app.openapi()


def test_critical_paths_and_methods_exist():
    paths = _spec()["paths"]
    for path, methods in CRITICAL_PATHS.items():
        assert path in paths, f"missing OpenAPI path {path}"
        missing = methods - set(paths[path])
        assert not missing, f"{path} missing methods {sorted(missing)}"


def test_login_returns_a_bearer_token():
    spec = _spec()
    content = spec["paths"]["/api/v1/login"]["post"]["responses"]["200"]["content"]
    schema = content["application/json"]["schema"]
    ref = schema.get("$ref")
    assert ref, f"login response has no schema ref: {schema}"
    token = spec["components"]["schemas"][ref.rsplit("/", 1)[-1]]
    assert "access_token" in token["properties"]
    assert "access_token" in token["required"]
    assert spec["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"


def test_expected_response_schemas_are_published():
    schemas = set(_spec()["components"]["schemas"])
    assert EXPECTED_SCHEMAS.issubset(schemas), sorted(EXPECTED_SCHEMAS - schemas)


def test_list_endpoints_accept_limit_up_to_5000():
    paths = _spec()["paths"]
    for path in PAGINATED_LISTS:
        params = paths[path]["get"].get("parameters", [])
        limit = next((p for p in params if p["name"] == "limit"), None)
        assert limit is not None, f"{path} has no limit parameter"
        schema = limit["schema"]
        assert schema.get("default") == 1000, f"{path} default limit is {schema.get('default')}"
        assert schema.get("maximum") == 5000, f"{path} max limit is {schema.get('maximum')}"
        assert any(p["name"] == "skip" for p in params), f"{path} has no skip parameter"


def test_structure_paginated_lists_expose_sort_parameter():
    paths = _spec()["paths"]
    for path in PAGINATED_LISTS:
        if not path.startswith("/api/v1/structure/"):
            continue
        params = paths[path]["get"].get("parameters", [])
        sort = next((p for p in params if p["name"] == "sort"), None)
        assert sort is not None, f"{path} has no sort parameter"
        assert sort.get("required") is False


def test_operation_ids_are_unique():
    """Duplicate operationIds break generated clients and some API tooling."""
    ids = []
    for operations in _spec()["paths"].values():
        for operation in operations.values():
            ids.append(operation.get("operationId"))
    duplicates = sorted({op_id for op_id in ids if ids.count(op_id) > 1})
    assert duplicates == [], f"duplicate operationIds: {duplicates}"
