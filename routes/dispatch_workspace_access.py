# NMTG_DISPATCH_WORKSPACE_ACCESS_V1
# Central workspace visibility policy.
# Read-only calculations; no database access.

DEPARTMENT_ROLES = (
    "ppc",
    "quality",
    "assembly",
    "packaging",
    "store",
    "sales",
    "dispatch",
)


def workspace_access(role, special_access=False):
    role = str(role or "").strip().lower()
    special_access = bool(special_access)

    full_access = role == "admin" or special_access

    if full_access:
        return {
            "default_workspace": "overview",
            "workspaces": list(DEPARTMENT_ROLES),
            "can_view_overview": True,
            "is_admin": True,
        }

    if role in DEPARTMENT_ROLES:
        return {
            "default_workspace": role,
            "workspaces": [role],
            # Retain existing overview compatibility for now.
            # Restrict only after all departmental queues are ready.
            "can_view_overview": True,
            "is_admin": False,
        }

    return {
        "default_workspace": "overview",
        "workspaces": [],
        "can_view_overview": True,
        "is_admin": False,
    }
