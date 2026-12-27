"""Safe structural checks for Kubernetes manifests in learner ZIP files."""
from __future__ import annotations

import re

import yaml
from yaml.tokens import AliasToken, AnchorToken

MAX_MANIFEST_BYTES = 1024 * 1024
MAX_YAML_TOKENS = 50000
MAX_MANIFEST_DOCUMENTS = 100
DNS_LABEL = re.compile(r"^[a-z0-9](?:[-a-z0-9]*[a-z0-9])?$")
SUPPORTED_WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob", "Pod"}


class StrictSafeLoader(yaml.SafeLoader):
    """SafeLoader variant that rejects duplicate mapping keys."""


def _construct_unique_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as exc:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                "unhashable mapping key", key_node.start_mark,
            ) from exc
        if duplicate:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                f"duplicate key {key!r}", key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


StrictSafeLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def validate_kubernetes_manifest(content: bytes, expected_kinds: str = "") -> tuple[bool, str]:
    """Validate YAML syntax and common Kubernetes object structure, without applying it."""
    if not content or len(content) > MAX_MANIFEST_BYTES:
        return False, "Manifest must be between 1 byte and 1 MB"
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False, "Manifest is not UTF-8 text"
    try:
        tokens = list(yaml.scan(text, Loader=StrictSafeLoader))
        if len(tokens) > MAX_YAML_TOKENS:
            return False, "Manifest has too many YAML tokens"
        if any(isinstance(token, (AliasToken, AnchorToken)) for token in tokens):
            return False, "YAML anchors and aliases are not accepted in assessment manifests"
        documents = list(yaml.load_all(text, Loader=StrictSafeLoader))
    except yaml.YAMLError as exc:
        problem = getattr(getattr(exc, "problem_mark", None), "line", None)
        location = f" near line {problem + 1}" if isinstance(problem, int) else ""
        return False, f"Invalid Kubernetes YAML{location}: {type(exc).__name__}"
    except (RecursionError, ValueError, TypeError):
        return False, "Manifest could not be safely parsed"
    if not documents or len(documents) > MAX_MANIFEST_DOCUMENTS:
        return False, "Manifest must contain 1 to 100 Kubernetes documents"

    identities = set()
    kinds = set()
    issues = []
    for index, obj in enumerate(documents, start=1):
        if not isinstance(obj, dict):
            issues.append(f"document {index}: expected a Kubernetes object")
            continue
        api_version = obj.get("apiVersion")
        kind = obj.get("kind")
        metadata = obj.get("metadata")
        if not isinstance(api_version, str) or not re.fullmatch(r"(?:[A-Za-z0-9.-]+/[A-Za-z0-9][A-Za-z0-9.+-]*|v[0-9]+(?:alpha[0-9]+|beta[0-9]+)?)", api_version):
            issues.append(f"document {index}: apiVersion is missing or malformed")
        if not isinstance(kind, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,62}", kind):
            issues.append(f"document {index}: kind is missing or malformed")
            continue
        kinds.add(kind)
        if not isinstance(metadata, dict):
            issues.append(f"document {index} ({kind}): metadata must be an object")
            continue
        name = metadata.get("name")
        namespace = metadata.get("namespace", "default")
        if not isinstance(name, str) or len(name) > 253 or not _valid_dns_subdomain(name):
            issues.append(f"document {index} ({kind}): metadata.name must be a valid DNS name")
        if not isinstance(namespace, str) or not _valid_dns_subdomain(namespace):
            issues.append(f"document {index} ({kind}): metadata.namespace must be a valid DNS name")
        if isinstance(name, str):
            identity = (api_version, kind, namespace, name)
            if identity in identities:
                issues.append(f"document {index} ({kind}/{name}): duplicate resource in this file")
            identities.add(identity)
        issues.extend(_validate_resource(kind, obj, index))

    wanted = [item.strip() for item in expected_kinds.split(",") if item.strip()]
    invalid_wanted = [item for item in wanted if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,62}", item)]
    if invalid_wanted:
        return False, "Expected Kubernetes kinds must be comma-separated resource names"
    missing = [item for item in wanted if item not in kinds]
    if missing:
        issues.append("required kinds missing: " + ", ".join(missing[:10]))

    if issues:
        return False, "; ".join(issues[:12])[:1000]
    kind_summary = ", ".join(sorted(kinds)[:10])
    suffix = "…" if len(kinds) > 10 else ""
    return True, f"Parsed {len(documents)} Kubernetes resource(s): {kind_summary}{suffix}"


def _valid_dns_subdomain(value: str) -> bool:
    if not value or len(value) > 253:
        return False
    return all(len(label) <= 63 and bool(DNS_LABEL.fullmatch(label)) for label in value.split("."))


def _validate_resource(kind: str, obj: dict, index: int) -> list[str]:
    errors = []
    spec = obj.get("spec")
    if kind in SUPPORTED_WORKLOADS and not isinstance(spec, dict):
        return [f"document {index} ({kind}): spec must be an object"]

    template = None
    if kind in {"Deployment", "StatefulSet", "DaemonSet", "Job"} and isinstance(spec, dict):
        template = spec.get("template")
    elif kind == "CronJob" and isinstance(spec, dict):
        template = ((spec.get("jobTemplate") or {}).get("spec") or {}).get("template") if isinstance(spec.get("jobTemplate"), dict) else None
    elif kind == "Pod":
        template = obj

    if kind in {"Deployment", "StatefulSet"} and isinstance(spec, dict):
        selector = (spec.get("selector") or {}).get("matchLabels") if isinstance(spec.get("selector"), dict) else None
        labels = ((template or {}).get("metadata") or {}).get("labels") if isinstance(template, dict) else None
        if not isinstance(selector, dict) or not selector:
            errors.append(f"document {index} ({kind}): spec.selector.matchLabels is required")
        elif not isinstance(labels, dict) or any(labels.get(key) != value for key, value in selector.items()):
            errors.append(f"document {index} ({kind}): pod-template labels must match the selector")
    if template is not None:
        pod_spec = template.get("spec") if isinstance(template, dict) else None
        containers = pod_spec.get("containers") if isinstance(pod_spec, dict) else None
        if not isinstance(containers, list) or not containers:
            errors.append(f"document {index} ({kind}): pod template needs at least one container")
        else:
            names = set()
            for container in containers:
                if not isinstance(container, dict) or not isinstance(container.get("name"), str) or not container.get("name"):
                    errors.append(f"document {index} ({kind}): each container needs a name")
                    continue
                if container["name"] in names:
                    errors.append(f"document {index} ({kind}): container names must be unique")
                names.add(container["name"])
                image = container.get("image")
                if not isinstance(image, str) or not image.strip():
                    errors.append(f"document {index} ({kind}): container {container['name']} needs an image")
    if kind == "Service" and isinstance(spec, dict):
        ports = spec.get("ports")
        if not isinstance(ports, list) or not ports:
            errors.append(f"document {index} (Service): spec.ports must contain at least one port")
        else:
            for port in ports:
                if not isinstance(port, dict) or isinstance(port.get("port"), bool) or not isinstance(port.get("port"), int) or not 1 <= port["port"] <= 65535:
                    errors.append(f"document {index} (Service): each service port must be between 1 and 65535")
                    break
    if kind == "Ingress" and isinstance(spec, dict) and not spec.get("rules") and not spec.get("defaultBackend"):
        errors.append(f"document {index} (Ingress): add at least one rule or a defaultBackend")
    return errors
