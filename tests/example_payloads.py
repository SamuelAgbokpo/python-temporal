"""Example ClickUp webhook payloads for testing"""

ONBOARDING_WEBHOOK_PAYLOAD = {
    "event": "taskCreated",
    "task": {
        "id": "task_12345",
        "name": "John Doe - Onboarding",
        "status": {
            "status": "approved"
        },
        "custom_fields": [
            {"name": "Employee Name", "value": "John Doe"},
            {"name": "Work Email", "value": "john.doe@company.com"},
            {"name": "Role", "value": "Senior Engineer"},
            {"name": "GitHub Username", "value": "johndoe"},
            {"name": "Backend Team", "value": True},
            {"name": "Frontend Team", "value": False},
            {"name": "DevOps Team", "value": False},
            {"name": "Provision Access", "value": True},
        ],
        "checklist": {}
    },
    "list": {
        "name": "Onboarding Requests"
    }
}

OFFBOARDING_WEBHOOK_PAYLOAD = {
    "event": "taskUpdated",
    "task": {
        "id": "task_67890",
        "name": "Jane Smith - Offboarding",
        "status": {
            "status": "approved"
        },
        "custom_fields": [
            {"name": "Employee Name", "value": "Jane Smith"},
            {"name": "Work Email", "value": "jane.smith@company.com"},
            {"name": "GitHub Username", "value": "janesmith"},
            {"name": "End Date", "value": "2024-12-31"},
        ],
        "checklist": {}
    },
    "list": {
        "name": "Offboarding Requests"
    }
}


def get_onboarding_payload(**overrides):
    """
    Get onboarding webhook payload with optional overrides
    
    Args:
        **overrides: Field overrides for customization
        
    Returns:
        Webhook payload dictionary
    """
    payload = ONBOARDING_WEBHOOK_PAYLOAD.copy()
    
    # Apply overrides
    if "task_id" in overrides:
        payload["task"]["id"] = overrides["task_id"]
    if "employee_name" in overrides:
        for field in payload["task"]["custom_fields"]:
            if field["name"] == "Employee Name":
                field["value"] = overrides["employee_name"]
    if "work_email" in overrides:
        for field in payload["task"]["custom_fields"]:
            if field["name"] == "Work Email":
                field["value"] = overrides["work_email"]
    if "github_username" in overrides:
        for field in payload["task"]["custom_fields"]:
            if field["name"] == "GitHub Username":
                field["value"] = overrides["github_username"]
    
    return payload


def get_offboarding_payload(**overrides):
    """
    Get offboarding webhook payload with optional overrides
    
    Args:
        **overrides: Field overrides for customization
        
    Returns:
        Webhook payload dictionary
    """
    payload = OFFBOARDING_WEBHOOK_PAYLOAD.copy()
    
    # Apply overrides
    if "task_id" in overrides:
        payload["task"]["id"] = overrides["task_id"]
    if "employee_name" in overrides:
        for field in payload["task"]["custom_fields"]:
            if field["name"] == "Employee Name":
                field["value"] = overrides["employee_name"]
    if "work_email" in overrides:
        for field in payload["task"]["custom_fields"]:
            if field["name"] == "Work Email":
                field["value"] = overrides["work_email"]
    if "github_username" in overrides:
        for field in payload["task"]["custom_fields"]:
            if field["name"] == "GitHub Username":
                field["value"] = overrides["github_username"]
    
    return payload
