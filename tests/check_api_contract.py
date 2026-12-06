"""Check that FastAPI routes, parameters and response fields agree with OpenAPI."""

from pathlib import Path

import yaml

from pg_load_forecast.api.app import app


ROOT = Path(__file__).resolve().parents[1]


def resolve(document, node):
    if "$ref" not in node:
        return node
    reference = document
    for part in node["$ref"].removeprefix("#/").split("/"):
        reference = reference[part]
    return reference


def json_schema(response):
    return response["content"]["application/json"]["schema"]


def check(contract, actual):
    assert set(contract["paths"]) == set(actual["paths"]), "API paths differ"
    for path, methods in contract["paths"].items():
        assert set(methods) == set(actual["paths"][path]), (path, "HTTP methods differ")
        for method, desired in methods.items():
            generated = actual["paths"][path][method]
            assert generated["operationId"] == desired["operationId"], (path, "operationId")
            parameters = {(p["in"], p["name"]): p for p in generated.get("parameters", [])}
            desired_parameters = [resolve(contract, p) for p in desired.get("parameters", [])]
            assert set(parameters) == {(p["in"], p["name"]) for p in desired_parameters}, (path, "parameters")
            for parameter in desired_parameters:
                candidate = parameters[(parameter["in"], parameter["name"])]
                assert bool(candidate.get("required")) == bool(parameter.get("required")), (path, parameter["name"])
                definition = resolve(actual, candidate["schema"])
                for feature in ("enum", "minimum", "maximum", "default"):
                    expected = parameter["schema"].get(feature)
                    if expected is not None:
                        assert definition.get(feature, candidate["schema"].get(feature)) == expected, (
                            path, parameter["name"], feature,
                        )
            for code, response in desired["responses"].items():
                expected = resolve(contract, json_schema(resolve(contract, response)))
                given = resolve(actual, json_schema(generated["responses"][code]))
                assert set(expected.get("required", [])) == set(given.get("required", [])), (path, code, "response fields")


if __name__ == "__main__":
    with (ROOT / "docs" / "openapi.yaml").open(encoding="utf-8") as source:
        check(yaml.safe_load(source), app.openapi())
    print("OpenAPI paths, parameters and response fields match")
