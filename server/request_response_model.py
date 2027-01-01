from datetime import datetime, timedelta
import re
from typing import List, Literal, Optional, Union
import uuid

from pydantic import BaseModel, Field, field_validator, model_validator

#: Where users are sent for load tests too long to run from here.
AUTOPILOT_PORTAL_URL = "https://www.osautopilot.com"

# Load profile defaults and bounds. These mirror the backend's
# com.oniesoft.util.LoadProfileValidator, which is the source of truth — it applies
# the defaults itself when a field is omitted. They are restated here only so the
# run-tests skill can show the user what will be used before starting a run.
DEFAULT_VIRTUAL_USERS = 100
DEFAULT_DURATION = "1m"
DEFAULT_RAMP_PATTERN = "linear"
MAX_VIRTUAL_USERS = 50000

#: This plugin's own ceiling on load-test duration — stricter than the backend, which
#: accepts hours. Anything longer is redirected to AUTOPILOT_PORTAL_URL.
MAX_DURATION_MINUTES = 3
MAX_DURATION_SECONDS = MAX_DURATION_MINUTES * 60

#: The load profile shown to the user before a Performance run starts.
LOAD_PROFILE_DEFAULTS = {
    "virtualUsers": DEFAULT_VIRTUAL_USERS,
    "rampPattern": DEFAULT_RAMP_PATTERN,
    "duration": DEFAULT_DURATION,
}

ALLOWED_DEFECT_STATES = {"Open", "Inprogress", "Reopened", "Closed", "Rejected"}
ALLOWED_DEFECT_PRIORITIES = {"Minor", "Major", "Blocker", "Critical"}
ALLOWED_DEFECT_STATUSES = {
    "Assigned",
    "Planned",
    "Fix Inprogress",
    "In Review",
    "In Test",
    "Bug Reproduced",
    "Fix Failed",
    "Fixed",
    "Verified",
    "Automated",
    "Done",
    "Duplicate",
    "Not a Bug",
    "Won't Fix",
    "UnAssigned",
}
ALLOWED_TEST_MODES = {"Web", "API", "Mobile", "Performance"}
ALLOWED_TEST_TYPES = {"Automation", "Manual", "AI Automated", "AI Draft"}
ALLOWED_SEVERITIES = {"Minor", "Major", "Blocker", "Critical"}
ALLOWED_TEST_RUN_STATUSES = {
    "New",
    "Completed",
    "Scheduled",
    "Auto Scheduled",
    "Auto Trigger",
    "Skipped",
    "Scheduled Computed",
    "Auto Scheduled Completed",
    "Auto Trigger Completed",
    "In Progress",
    "Aborted",
}
ALLOWED_TEST_TYPES_FOR_TEST_RUN_FILTERS = {"Automation", "Manual", "AI Automated"}


def _normalize_csv_filter(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    parts = [item.strip() for item in value.split(",") if item.strip()]
    if not parts:
        return None
    return ",".join(parts)


class FeatureIdByNameOrUniqueKeyInput(BaseModel):
    projectId: Optional[uuid.UUID] = Field(
        None, description="ID of the project for which to retrieve feature ID"
    )
    identifier: str = Field(
        ..., description="Name or unique key of the feature to retrieve ID for"
    )


class FeatureCreationOutput(BaseModel):
    id: uuid.UUID = Field(..., description="ID of the feature")
    name: str = Field(..., description="Name of the feature")
    uniqueKey: Optional[str] = Field(
        None, description="Unique key generated for the feature"
    )


class FeatureCreationInput(BaseModel):
    name: str = Field(
        ..., description="Name of the feature to be created", max_length=20
    )
    description: str = Field(
        ..., description="Description of the feature to be created", max_length=600
    )
    companyId: uuid.UUID = Field(
        ..., description="ID of the company for which the module is being created"
    )
    projectId: Optional[uuid.UUID] = Field(
        None, description="ID of the project for which the feature is being created"
    )
    moduleId: uuid.UUID = Field(
        ..., description="ID of the module for which the feature is being created"
    )


class ModuleIdByNameOrUniqueKeyInput(BaseModel):
    projectId: Optional[uuid.UUID] = Field(
        None, description="ID of the project for which to retrieve module ID"
    )
    identifier: str = Field(
        ..., description="Name or unique key of the module to retrieve ID for"
    )


class ModuleOutputResponse(BaseModel):
    id: uuid.UUID = Field(..., description="ID of the module")
    moduleName: str = Field(..., description="Name of the module")
    uniqueKey: Optional[str] = Field(
        None, description="Unique key generated for the module"
    )


class ModuleCreationInput(BaseModel):
    moduleName: str = Field(
        ..., description="Name of the module to be created", max_length=20
    )
    description: str = Field(
        ..., description="Description of the module to be created", max_length=600
    )
    companyId: uuid.UUID = Field(
        ..., description="ID of the company for which the module is being created"
    )
    projectId: Optional[uuid.UUID] = Field(
        None, description="ID of the project for which the module is being created"
    )


class ProjectIdByNameInput(BaseModel):
    companyId: uuid.UUID = Field(
        ..., description="ID of the company for which to retrieve admin projects"
    )
    name: str = Field(
        ...,
        description="Name of the project to filter by when retrieving admin projects",
    )


class ProjectIdByNameOutput(BaseModel):
    id: uuid.UUID = Field(..., description="ID of the admin project")
    name: str = Field(..., description="Name of the admin project")


class GetEnvironmentDetailsByNameOrUniqueKeyInput(BaseModel):
    """Model representing the input for retrieving environment details by name or unique key"""

    identifier: str = Field(
        ...,
        description="Name or unique key of the web environment to retrieve details for",
    )
    projectId: Optional[uuid.UUID] = Field(
        None, description="ID of the project for which to retrieve module ID"
    )


class CreateWebEnvironmentOutput(BaseModel):
    """Model representing the output of creating a Web Environment"""

    id: uuid.UUID = Field(..., description="ID of the created web environment")
    uniqueKey: Optional[str] = Field(
        None, description="Unique key generated for the created web environment"
    )
    serverUrl: str = Field(..., description="URL of the created web environment")
    serverName: str = Field(..., description="Name of the created web environment")
    apiBaseURL: str = Field(
        ..., description="API base URL of the created web environment"
    )
    description: str = Field(
        ..., description="Description of the created web environment"
    )
    basicAuth: bool = Field(
        default=False, description="Indicates if basic authentication is enabled"
    )
    enableBook: bool = Field(
        default=False,
        description="Indicates if book is enabled for the web environment",
    )


class GetUserDetailsByIdOrEmailOrUniqueKeyInput(BaseModel):
    """Model representing the input for retrieving user details by ID, email, or unique key"""

    identifier: str = Field(
        ...,
        description="ID, email, or unique key of the user to retrieve details for",
    )
    companyId: uuid.UUID = Field(
        ..., description="ID of the company for which to retrieve user details"
    )


class GetUserDetailsOutput(BaseModel):
    """Model representing the output for retrieving user details by ID, email, or unique key"""

    empId: str = Field(..., description="Unique Key of the user")
    empName: str = Field(
        ...,
        description="Name of the user, can be used in createdBy, author, assignedTo and other user name fields while creating anything",
    )
    empEmail: str = Field(..., description="Email of the user")
    lastName: str = Field(..., description="Last name of the user")
    empRole: str = Field(..., description="Role of the user")
    userId: uuid.UUID = Field(..., description="User ID of the user")
    status: bool = Field(
        ..., description="Status of the user (active/inactive) true means active"
    )
    # deleted: bool = Field(
    #     ...,
    #     description="Indicates if the user is deleted or not, true means not deleted",
    # )
    projectList: list = Field(
        ..., description="List of projects associated with the user"
    )
    serversList: list = Field(
        ..., description="List of web and mobile environments associated with the user"
    )


class TestRunCreationInput(BaseModel):
    """Model representing the input for creating a test run"""

    testRunName: str = Field(..., description="Name of the test run")
    projectId: Optional[uuid.UUID] = Field(
        None, description="ID of the project for which the test run is being created"
    )
    createdBy: str = Field(
        ..., description="Name (EmpName) of the user who created the test run"
    )


class TestRunCreationOutput(BaseModel):
    """Model representing the output for creating a test run"""

    id: str = Field(..., description="ID of the created test run")
    testRunName: str = Field(..., description="Name of the created test run")
    uniqueKey: Optional[str] = Field(
        None, description="Unique key generated for the created test run"
    )


class TestRunDetailsInput(BaseModel):
    """Model representing the input for retrieving test run details"""

    nameOrUniqueKey: Optional[str] = Field(
        None,
        description="Name or unique key of the test run to retrieve details for",
    )
    projectId: Optional[uuid.UUID] = Field(
        None, description="ID of the project for which to retrieve test run details"
    )
    status: Optional[str] = Field(
        None,
        description="Status filter. Supports single or comma-separated values from New, Completed, Scheduled, Auto Scheduled, Auto Trigger, Skipped, Scheduled Computed, Auto Scheduled Completed, Auto Trigger Completed, In Progress, Aborted",
    )
    createdBy: Optional[str] = Field(
        None, description="Name or Emp Name of the user who created the test run"
    )

    @field_validator("status", mode="before")
    @classmethod
    def validate_status_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {
            "new": "New",
            "completed": "Completed",
            "scheduled": "Scheduled",
            "auto scheduled": "Auto Scheduled",
            "auto trigger": "Auto Trigger",
            "skipped": "Skipped",
            "scheduled computed": "Scheduled Computed",
            "auto scheduled completed": "Auto Scheduled Completed",
            "auto trigger completed": "Auto Trigger Completed",
            "in progress": "In Progress",
            "aborted": "Aborted",
        }
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid status value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_TEST_RUN_STATUSES))}"
            )

        return ",".join(converted)


class TestRunDetailsOutput(BaseModel):
    """Model representing the output for retrieving test run details"""

    id: str = Field(..., description="ID of the test run")
    testRunName: str = Field(..., description="Name of the test run")
    uniqueKey: Optional[str] = Field(None, description="Unique key of the test run")
    status: Optional[
        Literal[
            "New",
            "Completed",
            "Scheduled",
            "Auto Scheduled",
            "Auto Trigger",
            "Skipped",
            "Scheduled Computed",
            "Auto Scheduled Completed",
            "Auto Trigger Completed",
            "In Progress",
            "Aborted",
        ]
    ] = Field(None, description="Status of the test run")
    createdBy: Optional[str] = Field(
        None, description="Name or Emp Name of the user who created the test run"
    )
    testCaseCount: Optional[int] = Field(
        None, description="Number of test cases in the test run"
    )
    automationStatus: Optional[Literal["Completed", "New", "In Progress"]] = Field(
        None, description="Automation status of the test run"
    )
    scheduleTime: Optional[str] = Field(
        None, description="Scheduled time of the test run"
    )
    scheduleDate: Optional[str] = Field(
        None, description="Scheduled date of the test run"
    )
    executedAt: Optional[str] = Field(
        None, description="Execution date time of the test run"
    )
    executeTimeInMillis: Optional[int] = Field(
        None, description="Execution time in milliseconds of the test run"
    )
    passPercentage: Optional[float | str] = Field(
        None, description="Pass percentage of the test run"
    )


class AddOrRemoveTestCasesFromTestRunInput(BaseModel):
    """Model representing the input for adding or removing test cases from a test run"""

    id: uuid.UUID = Field(
        ...,
        description="ID of the test run to which test cases will be added or removed",
    )
    projectId: Optional[uuid.UUID] = Field(
        None,
        description="ID of the project for which to add or remove test cases from the test run",
    )
    status: Optional[str] = Field(
        None,
        description="Status of the test run. Supports single or comma-separated values from New, Completed, Scheduled, Auto Scheduled, Auto Trigger, Skipped, Scheduled Computed, Auto Scheduled Completed, Auto Trigger Completed, In Progress, Aborted",
    )
    nameOrUniqueKey: Optional[str] = Field(
        None,
        description="Name or unique key of the test case to be added or removed. Supports a single value or a comma-separated list. Unique keys are resolved directly to UUIDs before updating the test run.",
    )
    action: Literal["Add", "Remove"] = Field(
        ..., description="Action to be performed, accepting only 'Add' or 'Remove'"
    )
    testRunName: Optional[str] = Field(
        None,
        description="Name of the test run to which test cases will be added or removed",
    )
    # testCaseId: Optional[list[uuid.UUID]] = Field(
    #     ...,
    #     description="List of test case IDs to be added or removed from the test run. Can get these ids by providing filter criteria like module name, feature name, author, test mode, and test type while adding or removing test cases to the test run.",
    # )
    # testCaseIdsToRemove: Optional[list[uuid.UUID]] = Field(
    #     ..., description="List of test case IDs to be removed from the test run"
    # )
    moduleName: Optional[str] = Field(
        None,
        description="Module name filter for the test cases to be added or removed from the test run. Supports a single value or a comma-separated list of module names.",
    )
    featureName: Optional[str] = Field(
        None,
        description="Feature name filter for the test cases to be added or removed from the test run. Supports a single value or a comma-separated list of feature names.",
    )
    author: Optional[str] = Field(
        None,
        description="Author filter for the test cases to be added or removed from the test run. Supports a single value or a comma-separated list of author names.",
    )
    testMode: Optional[str] = Field(
        None,
        description="Test mode filter for the test cases to be added or removed from the test run. Supports one or more comma-separated values from 'Web', 'Api', 'Mobile', or 'Performance'.",
    )
    testType: Optional[str] = Field(
        None,
        description="Test type filter for the test cases to be added or removed from the test run. Supports one or more comma-separated values from 'Automation', 'Manual', or 'AI Automated'.",
    )
    severity: Optional[str] = Field(
        None,
        description="Severity filter for the test cases to be added or removed from the test run. Supports one or more comma-separated values from 'Minor', 'Major', 'Blocker', or 'Critical'.",
    )
    isPerformance: bool = Field(
        ..., description="isPerformance filter for test cases to be performance test cases or not, true means performance test cases"
    )

    @field_validator("nameOrUniqueKey", mode="before")
    @classmethod
    def normalize_name_or_unique_key_csv(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_csv_filter(value)

    @field_validator("status", mode="before")
    @classmethod
    def validate_status_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {
            "new": "New",
            "completed": "Completed",
            "scheduled": "Scheduled",
            "auto scheduled": "Auto Scheduled",
            "auto trigger": "Auto Trigger",
            "skipped": "Skipped",
            "scheduled computed": "Scheduled Computed",
            "auto scheduled completed": "Auto Scheduled Completed",
            "auto trigger completed": "Auto Trigger Completed",
            "in progress": "In Progress",
            "aborted": "Aborted",
        }
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid status value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_TEST_RUN_STATUSES))}"
            )

        return ",".join(converted)

    @field_validator("testMode", mode="before")
    @classmethod
    def validate_test_mode_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {"web": "Web", "api": "API", "mobile": "Mobile", "performance": "Performance"}
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid testMode value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_TEST_MODES))}"
            )

        return ",".join(converted)

    @field_validator("testType", mode="before")
    @classmethod
    def validate_test_type_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {
            "automation": "Automation",
            "ai automated": "AI Automated",
        }
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid testType value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_TEST_TYPES_FOR_TEST_RUN_FILTERS))}"
            )

        return ",".join(converted)

    @field_validator("severity", mode="before")
    @classmethod
    def validate_severity_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {
            "minor": "Minor",
            "major": "Major",
            "blocker": "Blocker",
            "critical": "Critical",
        }
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid severity value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_SEVERITIES))}"
            )

        return ",".join(converted)

    @field_validator("moduleName", "featureName", "author", mode="before")
    @classmethod
    def normalize_text_filters_csv(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_csv_filter(value)

class GetTestCasesUUIDByUniqueKeyOutput(BaseModel):
    """Model representing the output for retrieving test case UUIDs by unique keys in a project"""

    testCaseUUID: uuid.UUID = Field(
        ...,
        description="Test case UUID",
    )
    testMode: Optional[str] = Field(
        None,
        description="Test mode of test case"
    )
    uniqueKey: str = Field(
        ...,
        description="Unique key of test case"
    )
    testType: str = Field(
        ...,
        description="Test type of test case"
    )
    @field_validator("testMode", mode="before")
    @classmethod
    def validate_test_mode_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {"web": "Web", "api": "API", "mobile": "Mobile", "performance": "Performance"}
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid testMode value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_TEST_MODES))}"
            )

        return ",".join(converted)


class GetTestCasesUUIDByUniqueKeyInput(BaseModel):
    """Model representing the input for retrieving test case UUIDs by unique keys in a project"""

    uniqueKeys: list[str] = Field(
        ...,
        description="List of test case unique keys to resolve into UUIDs",
        min_length=1,
    )
    active: Optional[bool] = Field(
        False, description="Filter test cases by active status, true means active"
    )
    deleted: Optional[bool] = Field(
        False, description="Filter test cases by deleted status, true means deleted"
    )
    projectId: uuid.UUID = Field(
        ...,
        description="ID of the project for which to retrieve assigned environments for the user",
    )


class GetEnvironmentsAssignedToUserInput(BaseModel):
    """Model representing the input for retrieving environments assigned to a user"""

    userID: uuid.UUID = Field(
        ...,
        description="ID or userId of the user to retrieve assigned environments for",
    )
    projectId: Optional[uuid.UUID] = Field(
        None,
        description="ID of the project for which to retrieve assigned environments for the user",
    )


class GetEnvironmentsAssignedToUserOutput(BaseModel):
    """Model representing the output for retrieving environments assigned to a user"""

    id: uuid.UUID = Field(..., description="ID of the assigned environment")
    uniqueKey: Optional[str] = Field(
        None, description="Unique key of the assigned environment"
    )
    serverName: str = Field(..., description="Name of the assigned environment")
    serverUrl: str = Field(..., description="URL of the assigned environment")
    apiBaseURL: str = Field(..., description="API base URL of the assigned environment")
    description: str = Field(..., description="Description of the assigned environment")
    basicAuth: bool = Field(
        ...,
        description="Indicates if basic authentication is enabled for the assigned environment",
    )
    enableBook: bool = Field(
        ..., description="Indicates if book is enabled for the assigned environment"
    )
    deleted: bool = Field(
        ..., description="Indicates if the assigned environment is deleted or not"
    )


class GetProjectsAssignedToUserInput(BaseModel):
    """Model representing the input for retrieving projects assigned to a user"""

    userID: uuid.UUID = Field(
        ..., description="ID or userId of the user to retrieve assigned projects for"
    )


class GetProjectsAssignedToUserOutput(BaseModel):
    """Model representing the output for retrieving projects assigned to a user"""

    id: uuid.UUID = Field(..., description="ID of the assigned project")
    uniqueKey: Optional[str] = Field(
        None, description="Unique key of the assigned project"
    )
    projectName: str = Field(..., description="Name of the assigned project")
    admin: Optional[str] = Field(
        ..., description="Name of the admin of the assigned project"
    )
    deleted: bool = Field(
        ..., description="Indicates if the assigned project is deleted or not"
    )
    agileAccess: bool = Field(
        ..., description="Indicates if agile access is enabled for the assigned project"
    )


class GetUsersAssignedToProjectInput(BaseModel):
    """Model representing the input for retrieving users assigned to a project"""

    projectId: Optional[uuid.UUID] = Field(
        default=None,
        description="ID of the project to retrieve assigned users for; falls back to the configured default when omitted",
    )


class GetUsersAssignedToProjectOutput(BaseModel):
    """Model representing a user assigned to a project"""

    userId: uuid.UUID = Field(
        ...,
        description="Register/user ID — use for assignedToUUID on create_defect",
    )
    empName: str = Field(
        ...,
        description="Display name — use for assignedTo and other name fields on create_defect",
    )
    empEmail: Optional[str] = Field(None, description="Email of the user")
    empRole: Optional[str] = Field(None, description="Role of the user in the project")

    @model_validator(mode="before")
    @classmethod
    def _map_register_id(cls, data: object) -> object:
        # Backend ProfileResponseDto uses "id"; create_defect expects assignedToUUID.
        if isinstance(data, dict) and "userId" not in data and data.get("id"):
            data = {**data, "userId": data["id"]}
        return data


class GetTestCasesWithFiltersInAProjectInput(BaseModel):
    """Model representing the input for retrieving test cases with filters in a project"""

    nameOrUniqueKey: Optional[str] = Field(
        None, description="name or unique key of the test case"
    )
    projectId: Optional[uuid.UUID] = Field(
        default=None,
        description="ID of the project to search test cases in; falls back to the configured default when omitted",
    )
    active: Optional[bool] = Field(
        False, description="Filter test cases by active status, false means active"
    )
    deleted: Optional[bool] = Field(
        False, description="Filter test cases by deleted status, true means deleted"
    )
    testMode: Optional[str] = Field(
        None,
        description="Test mode to filter test cases, accepting only 'Web', 'API', 'Mobile', or 'Performance' or combination of these in comma separated format (e.g. Web,Api) to filter test cases belonging to any of the provided test modes",
    )
    author: Optional[str] = Field(
        None, description="Name of the author to filter test cases by author name"
    )
    severity: Optional[str] = Field(
        None,
        description="Severity to filter test cases, accepting only 'Minor', 'Major', 'Blocker', or 'Critical' or combination of these in comma separated format (e.g. Minor,Major) to filter test cases belonging to any of the provided severity",
    )
    testType: Optional[str] = Field(
        None,
        description="Test type to filter test cases, accepting only 'Automation', 'Manual', 'AI Automated', or 'AI Draft' or combination of these in comma separated format (e.g. Automation,Manual) to filter test cases belonging to any of the provided test types",
    )
    moduleName: Optional[str] = Field(
        None,
        description="Name of the module to filter test cases, can use combination of module names in comma separated format (e.g. Module1,Module2) to filter test cases belonging to any of the provided modules",
    )
    featureName: Optional[str] = Field(
        None,
        description="Name of the feature to filter test cases, can use combination of feature names in comma separated format (e.g. Feature1,Feature2) to filter test cases belonging to any of the provided features",
    )

    @field_validator("testMode", mode="before")
    @classmethod
    def validate_test_mode_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {"web": "Web", "api": "API", "mobile": "Mobile", "performance": "Performance"}
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid testMode value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_TEST_MODES))}"
            )

        return ",".join(converted)

    @field_validator("testType", mode="before")
    @classmethod
    def validate_test_type_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {
            "automation": "Automation",
            "manual": "Manual",
            "ai automated": "AI Automated",
            "ai draft": "AI Draft",
        }
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid testType value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_TEST_TYPES))}"
            )

        return ",".join(converted)

    @field_validator("severity", mode="before")
    @classmethod
    def validate_severity_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None

        canonical_map = {
            "minor": "Minor",
            "major": "Major",
            "blocker": "Blocker",
            "critical": "Critical",
        }
        converted: list[str] = []
        invalid: list[str] = []

        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)

        if invalid:
            raise ValueError(
                f"Invalid severity value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_SEVERITIES))}"
            )

        return ",".join(converted)


class GetTestCasesWithFiltersInAProjectOutput(BaseModel):
    """Model representing the output for retrieving test cases with filters in a project"""

    id: uuid.UUID = Field(..., description="ID of the test case")
    uniqueKey: Optional[str] = Field(None, description="Unique key of the test case")
    testCaseName: str = Field(..., description="Title of the test case")
    module: str = Field(..., description="Module of the test case")
    feature: str = Field(..., description="Feature of the test case")
    testType: Literal["Automation", "Manual", "AI Automated", "AI Draft"] = Field(
        ..., description="Test type of the test case"
    )
    testMode: Literal["Web", "API", "Mobile", "Performance"] = Field(
        ..., description="Test mode of the test case"
    )
    author: str = Field(..., description="Author of the test case")
    severity: Literal["Minor", "Major", "Blocker", "Critical"] = Field(
        ..., description="Severity of the test case"
    )
    createdAt: str = Field(..., description="Creation date of the test case")
    updatedAt: str = Field(..., description="Last update date of the test case")
    avgTime: Optional[int] = Field(
        None, description="Average execution time in seconds of the test case"
    )
    jiraDefectId: Optional[str] = Field(
        None, description="Jira defect ID linked to the test case, if any"
    )


class GetTestCasesWithFiltersInAProjectOutputLarge(BaseModel):
    """Model representing the output for retrieving test cases with filters in a project with large data"""

    id: uuid.UUID = Field(..., description="ID of the test case")
    uniqueKey: Optional[str] = Field(None, description="Unique key of the test case")
    testCaseName: str = Field(..., description="Title of the test case")


class RunTestCaseInput(BaseModel):
    """Model representing the input for running a test case"""

    testCaseId: uuid.UUID = Field(..., description="ID of the test case to be executed")
    userId: uuid.UUID = Field(
        ..., description="ID of the test run in which the test case will be executed"
    )
    browserType: Optional[Literal["Chrome", "Firefox", "Edge", "Safari"]] = Field(
        default="Chrome",
        description="Browser type in which to execute the test case, accepting only 'Chrome', 'Firefox', 'Edge', or 'Safari'",
    )
    envId: uuid.UUID = Field(
        ..., description="ID of the environment in which to execute the test case"
    )
    platform: Optional[str] = Field(
        default=None,
        description=(
            "Where to run. Required for Web and Mobile: the `platform` of the place the user "
            "chose, from get_run_locations or start_local_setup. Leave out for other test "
            "modes; they run on the Oniesoft server."
        ),
    )
    apkId: Optional[uuid.UUID] = Field(
        None,
        description=(
            "ID of the uploaded app to test, from get_mobile_apps. Required for Mobile "
            "test cases, leave out for every other test mode."
        ),
    )
    # Load profile — Performance test cases only. Left as None rather than given
    # defaults here on purpose: the backend's LoadProfileValidator already owns the
    # defaults (100 VUs / "1m" / "linear"), and duplicating them client-side is how
    # they drift. Omitted fields are dropped from the payload so the backend applies
    # its own. See LOAD_PROFILE_DEFAULTS for the values surfaced to the user.
    virtualUsers: Optional[int] = Field(
        None,
        ge=1,
        le=MAX_VIRTUAL_USERS,
        description=(
            "Number of virtual users to simulate. Performance test cases only. "
            f"Omit to use the backend default ({DEFAULT_VIRTUAL_USERS})."
        ),
    )
    rampPattern: Optional[Literal["linear", "incremental", "waved"]] = Field(
        None,
        description=(
            "Ramp pattern: 'linear', 'incremental', or 'waved'. Performance test "
            f"cases only. Omit to use the backend default ('{DEFAULT_RAMP_PATTERN}')."
        ),
    )
    duration: Optional[str] = Field(
        None,
        description=(
            "Load test duration as '<int>[smh]' (e.g. '30s', '2m') or a bare integer "
            "of seconds. Performance test cases only. Capped at "
            f"{MAX_DURATION_MINUTES} minutes from this plugin. Omit to use the "
            f"backend default ('{DEFAULT_DURATION}')."
        ),
    )

    @field_validator("platform")
    @classmethod
    def strip_platform_spaces(cls, value: Optional[str]) -> Optional[str]:
        """'local, <id>' -> 'local,<id>': the agent uses the parts exactly as sent."""
        return ",".join(p.strip() for p in value.split(",")) if value else value

    @field_validator("rampPattern", mode="before")
    @classmethod
    def normalize_ramp_pattern(cls, value: Optional[str]) -> Optional[str]:
        """Accept 'Linear'/'LINEAR' etc. — the backend lower-cases these anyway."""
        if value is None or not isinstance(value, str):
            return value
        return value.strip().lower()

    @field_validator("duration", mode="before")
    @classmethod
    def validate_duration(cls, value: Optional[str]) -> Optional[str]:
        """Parse the backend's duration grammar, then enforce this plugin's cap.

        The cap is enforced here rather than only in the run-tests skill so that it
        holds however run_test_case is reached — skill instructions can be skipped,
        a model-level validator cannot. Long-running load tests belong on the
        official portal, which is built to supervise them.
        """
        if value is None:
            return None
        raw = str(value).strip()
        if not raw:
            return None

        match = re.fullmatch(r"(\d+)([smh])", raw)
        if match:
            amount, unit = int(match.group(1)), match.group(2)
            seconds = amount * {"s": 1, "m": 60, "h": 3600}[unit]
        elif raw.isdigit():
            # The backend also accepts a bare positive integer of seconds.
            seconds = int(raw)
        else:
            raise ValueError(
                f'duration must be "<int>[smh]" (e.g. "30s", "2m") or a positive '
                f'integer of seconds, but was "{value}"'
            )

        if seconds <= 0:
            raise ValueError(f'duration must be greater than zero, but was "{value}"')

        if seconds > MAX_DURATION_SECONDS:
            raise ValueError(
                f"duration {raw} exceeds the {MAX_DURATION_MINUTES}-minute limit for "
                f"test runs started from this plugin. Run longer load tests from the "
                f"Autopilot portal instead: {AUTOPILOT_PORTAL_URL}"
            )
        return raw


class GetMobileAppsInput(BaseModel):
    """Input for listing the mobile apps uploaded to a project"""

    projectId: Optional[uuid.UUID] = Field(
        None, description="ID of the project whose apps to list"
    )


class MobileAppOutput(BaseModel):
    """An uploaded mobile app"""

    id: uuid.UUID = Field(..., description="Pass as `apkId` to run_test_case")
    uniqueKey: Optional[str] = None
    fileName: Optional[str] = None
    fileOriginalName: Optional[str] = None
    os: Literal["Android", "iOS"] = Field(
        ..., description="The device must run the same operating system"
    )
    uploadBy: Optional[str] = None
    createdAt: Optional[str] = None


class GetRunLocationsInput(BaseModel):
    """Input for listing where a user can run a Web or Mobile test case"""

    testMode: Literal["Web", "Mobile"] = Field(..., description="Test mode of the test case")
    userID: uuid.UUID = Field(..., description="ID of the user running the test")
    projectId: Optional[uuid.UUID] = Field(
        default=None, description="ID of the project the test case belongs to"
    )


class RunLocationOutput(BaseModel):
    """A place to run. Never add the integration's username, accessKey or url here: they
    are the customer's Sauce Labs / BrowserStack credentials."""

    type: str = Field(..., description="'local', 'server', 'sauce-labs' or 'browser-stack'")
    name: str
    platform: Optional[str] = Field(
        default=None,
        description=(
            "Pass unchanged as `platform` to run_test_case. Empty for 'local': "
            "start_local_setup returns it once this computer is ready."
        ),
    )
    recommended: bool = False
    bookToUse: bool = Field(
        default=False, description="True if the platform marks this device as 'Book to Use'"
    )


BROWSERS = Literal["Chrome", "Firefox", "Edge", "Safari"]


class CheckLocalSetupInput(BaseModel):
    """Input for checking whether this computer can run tests"""

    testMode: Literal["Web", "Mobile"] = Field(..., description="Test mode of the test case")
    browserType: BROWSERS = Field(default="Chrome", description="Web only: browser to run in")
    apkId: Optional[uuid.UUID] = Field(
        default=None,
        description=(
            "Mobile only: app under test, from get_mobile_apps. When given, running devices "
            "also report whether it is installed."
        ),
    )


class StartLocalSetupInput(BaseModel):
    """Input for getting this computer ready to run a test"""

    testMode: Literal["Web", "Mobile"] = Field(..., description="Test mode of the test case")
    browserType: BROWSERS = Field(default="Chrome", description="Web only: browser to run in")
    deviceId: Optional[str] = Field(
        default=None,
        description="Mobile only, required: `id` of the device chosen from check_local_setup",
    )
    apkId: Optional[uuid.UUID] = Field(
        default=None, description="Mobile only, required: app under test, from get_mobile_apps"
    )
    appPath: Optional[str] = Field(
        default=None,
        description=(
            "Mobile only: app file on this computer to install on the device first: .apk for "
            "Android, .app for an iOS simulator. Only a path the user gave."
        ),
    )
    tunnelClientPath: Optional[str] = Field(
        default=None,
        description="Folder of a tunnel client the user already has, if it wasn't found",
    )
    confirmedDownloads: list[Literal["tunnel-client", "appium", "appium-driver", "browser"]] = Field(
        default_factory=list,
        description=(
            "Downloads the user has agreed to in this conversation. Never fill this in "
            "without asking them; leave it empty on the first call."
        ),
    )

    @model_validator(mode="after")
    def _mobile_needs_device_and_app(self) -> "StartLocalSetupInput":
        if self.testMode == "Mobile" and not (self.deviceId and self.apkId):
            raise ValueError("A Mobile setup needs `deviceId` and `apkId`; let the user choose them.")
        return self


class ScheduleTestRunInput(BaseModel):
    """Model representing the input for scheduling a test run"""

    id: uuid.UUID = Field(
        ...,
        description="ID of the test run to be scheduled",
    )
    projectId: Optional[uuid.UUID] = Field(
        None,
        description="ID of the project for which to schedule the test run",
    )
    scheduledDate: str = Field(
        ...,
        description="Scheduled date for the test run execution in YYYY-MM-DD format (e.g. '2024-12-31')",
    )
    scheduledTime: str = Field(
        description="Scheduled time for the test run execution in HH:mm format (e.g. '23:59'). ",
    )
    userTimezone: str = Field(
        ...,
        description="Timezone of the user scheduling the test run, in IANA format (e.g. 'America/New_York')",
    )
    environment: str = Field(
        ...,
        description="Environment Name in which to run the test (e.g. 'staging', 'production')",
    )
    envID: uuid.UUID = Field(
        ...,
        description="Environment ID in which to run the test",
    )
    userID: uuid.UUID = Field(
        ...,
        description="User ID of the user scheduling the test run",
    )
    userName: str = Field(
        ...,
        description="Name of the user scheduling the test run",
    )


class CloneTestRunInput(BaseModel):
    """Model representing the input for cloning a test run"""

    id: uuid.UUID = Field(
        ...,
        description="ID of the test run to be cloned",
    )
    projectId: Optional[uuid.UUID] = Field(
        None,
        description="ID of the project for which to clone the test run",
    )
    testRunName: str = Field(
        ...,
        description="Name of the test run to be cloned",
    )
    userName: str = Field(
        ...,
        description="Name of the user cloning the test run",
    )
    userId: uuid.UUID = Field(
        ...,
        description="ID of the user cloning the test run",
    )


class ClonedTestRunOutput(BaseModel):
    """Model representing the output for cloning a test run"""

    id: uuid.UUID = Field(
        ...,
        description="ID of the newly cloned test run",
    )
    testRunName: str = Field(
        ...,
        description="Name of the newly cloned test run",
    )
    uniqueKey: Optional[str] = Field(
        None, description="Unique key generated for the newly cloned test run"
    )


class ElementUpdateInput(BaseModel):
    """Model representing the input for updating an element"""

    id: uuid.UUID = Field(
        ...,
        description="ID of the element to be updated",
    )
    createdBy: str = Field(
        ...,
        description="Name of the user who created the element",
    )
    selector: Optional[str] = Field(
        default="selector",
        description="Selector like xpath and css for the element to be updated",
    )
    testMode: Literal["Web", "Mobile"] = Field(
        default="Web",
        description="Test mode for the element, accepting only 'Web', 'API', or 'Mobile'",
    )
    feature: Optional[uuid.UUID] = Field(
        default=None,
        description="Feature UUID to which the element belongs, if any",
    )
    module: Optional[str] = Field(
        default=None,
        description="Module NAME to which the element belongs, if any",
    )
    name: Optional[str] = Field(
        default=None,
        description="Name of the element to be updated",
    )
    projectId: Optional[uuid.UUID] = Field(
        None,
        description="ID of the project to which the element belongs",
    )


class ElementOutputResponse(BaseModel):
    """Model representing the output for an element"""

    id: uuid.UUID = Field(
        ...,
        description="ID of the element",
    )
    name: str = Field(
        ...,
        description="Name of the element",
    )
    uniqueKey: Optional[str] = Field(
        None, description="Unique key generated for the element"
    )
    selector: str = Field(
        ...,
        description="Selector like xpath and css for the element",
    )


class ElementCreationInput(BaseModel):
    """Model representing the input for creating an element"""

    name: str = Field(
        ...,
        description="Name of the element to be created",
    )
    selector: str = Field(
        ...,
        description="Selector like xpath and css for the element to be created",
    )
    testMode: Literal["Web", "Mobile"] = Field(
        default="Web",
        description="Test mode for the element, accepting only 'Web' or 'Mobile'",
    )
    feature: uuid.UUID = Field(
        ...,
        description="Feature UUID to which the element belongs",
    )
    module: str = Field(
        ...,
        description="Module name to which the element belongs",
    )
    projectId: Optional[uuid.UUID] = Field(
        None,
        description="ID of the project to which the element belongs",
    )
    createdBy: str = Field(
        ...,
        description="Name of the user who is creating the element",
    )


class ElementCreationOutput(BaseModel):
    """Model representing the output for creating an element"""

    id: uuid.UUID = Field(
        ...,
        description="ID of the created element",
    )
    name: str = Field(
        ...,
        description="Name of the created element",
    )
    createdBy: str = Field(
        ...,
        description="Name of the user who created the element",
    )
    selector: str = Field(
        ...,
        description="Selector like xpath and css for the created element",
    )


class WaitForCaseExecutionInput(BaseModel):
    """Model representing the input for waiting for execution of a test case"""

    testCaseId: uuid.UUID = Field(
        ..., description="ID of the test case to wait for execution"
    )


class TestCaseResultOutput(BaseModel):
    """Model representing the output for waiting for execution of a test case"""

    testCaseId: uuid.UUID = Field(..., description="ID of the test case")
    status: Literal["Pass", "Fail", "Skip", "Aborted", "In Progress"] = Field(
        ...,
        description=(
            "'Pass', 'Fail', 'Skip' or 'Aborted' once finished. 'In Progress' means it is "
            "still running: call wait_for_test_execution_completion again."
        ),
    )
    executeTime: str = Field(
        default="", description="How long the test case took, e.g. '5321 ms'; empty if unknown"
    )
    traceStack: str = Field(
        default="",
        description="Complete log of test case with each test step and its execution status",
    )
    imageUrl: str = Field(
        default="",
        description="Screenshot url of the failed test case"
    )
    message: str = Field(
        default="", description="Extra context when there is no normal result to show"
    )


class TestDataEntry(BaseModel):
    field: str = Field(
        ..., description="Name or placeholder name of the test data field"
    )
    value: str = Field(..., description="Value of the test data field")
    type: str = Field(
        default="text",
        description="Type of the test data field. For every thing it is 'text' when upload file then it is 'file'",
    )


class ClaudeElement(BaseModel):
    """An element with real locators, supplied by the agent (Phase 2 output)."""

    name: str = Field(
        ..., description="Name of the element, e.g., 'email_textbox' — no el: prefix"
    )
    css_selector: Optional[str] = Field(
        default=None, description="Primary CSS selector saved to DB"
    )
    xpath: Optional[str] = Field(
        default=None, description="Fallback XPath selector, stored for reference"
    )


class ClaudeTestCaseInput(BaseModel):
    """A single test case authored by the agent in Phase 1/2."""

    name: str = Field(
        ..., description="Name of the test case, e.g., 'Login with valid credentials'"
    )
    description: str = Field(..., description="Description of the test case")
    type: Literal["Functional +Ve", "Functional -Ve", "Other"] = Field(
        default="Functional +Ve",
        description="Type of the test case, e.g., 'Functional +Ve' or 'Functional -Ve'",
    )
    priority: Literal["Minor", "Major", "Blocker", "Critical"] = Field(
        default="Major",
        description="Priority of the test case, e.g., 'Minor', 'Major', 'Blocker', 'Critical'",
    )
    test_phase: str = Field(
        default="QA", description="Test phase of the test case, e.g., 'QA'"
    )
    steps: List[str] = Field(
        ..., description="Steps of the test case, already in autopilot format"
    )
    elements: List[ClaudeElement] = Field(
        default_factory=list, description="List of elements involved in the test case"
    )
    test_data: List[TestDataEntry] = Field(
        default_factory=list, description="List of test data entries for the test case"
    )
    file_ids: List[str] = Field(
        default_factory=list,
        description=(
            "IDs of uploaded CSV data files this test case references (from "
            "upload_datafile). Empty for non-CSV-driven test cases. Requires a "
            "matching field on the backend's zero-LLM test-case model — see "
            "docs/backend-performance-test-fileids.md."
        ),
    )


class CreateTestCaseFromClaudeRequest(BaseModel):
    """Batch request from the plugin — no server-side LLM re-analysis needed.

    The `Claude` in this class name mirrors the backend route it maps to
    (`/create-from-claude`); it is a wire-contract name, not a host reference.
    """

    test_cases: List[ClaudeTestCaseInput]
    module: str = Field(..., description="Module name for the test cases")
    feature: uuid.UUID = Field(..., description="Feature ID for the test cases")
    test_mode: Literal["Web", "API", "Mobile", "Performance"] = Field(
        ..., description="Test mode, e.g., 'Web', 'API', 'Mobile', 'Performance'"
    )
    project_id: Optional[uuid.UUID] = Field(
        None, description="Project ID for the test cases"
    )
    user_id: Optional[uuid.UUID] = Field(None, description="User ID for the test cases")
    created_by: str = Field(
        ...,
        description="Name of the user creating the test cases, get from get_user_details_by_id_or_email_or_unique_key if not have",
    )
    browser_type: Literal["Chrome", "Firefox", "Safari", "Edge"] = Field(
        default="Chrome", description="Browser type for the test cases, e.g., 'Chrome'"
    )
    platform: str = Field(
        default="",
        description="Platform for the test cases, e.g., 'web', 'mobile', 'api'",
    )
    env_id: str = Field(default="", description="Environment ID for the test cases")
    apk_id: str = Field(default="", description="APK ID for the test cases")


class UploadDataFileInput(BaseModel):
    """Input for uploading a CSV data file to the platform's data-files store (/create-datafile)."""

    file_path: str = Field(
        ...,
        description="Local filesystem path to the CSV file to upload — already generated and validated",
    )
    file_name: str = Field(
        ...,
        max_length=20,
        pattern=r"^[A-Za-z0-9_-]+$",
        description=(
            "Bare identifier to register the file under — NO extension and NO characters "
            "other than letters/numbers/underscore/hyphen (server-validated: this exact "
            "string is the <name> token in {{data.<name>.<column>}} placeholders, which "
            "can't contain a '.'). HARD LIMIT: 20 characters. E.g. 'ord_load1' (9 chars), "
            "not 'ord_load1.csv'."
        ),
    )
    project_id: Optional[uuid.UUID] = Field(
        None, description="Project ID for the upload. Falls back to plugin default when omitted."
    )
    uploaded_by: str = Field(
        ...,
        max_length=40,
        description="Plain human display name of the uploader (empName) — same convention as save_claude_test_cases' created_by. Never an email or UUID.",
    )
    need_to_update: bool = Field(
        default=False,
        description="Set true only when replacing/updating a previously uploaded file with the same identity",
    )


class DataFileUploadOutput(BaseModel):
    """Response from uploading a data file — id is what goes into a test case's file_ids."""

    id: uuid.UUID = Field(..., description="File ID — use this in a test case's file_ids list")
    projectId: Optional[uuid.UUID] = Field(None, description="Project the file belongs to")
    uniqueKey: Optional[str] = Field(None, description="Unique key of the uploaded file")
    fileName: Optional[str] = Field(None, description="Registered file name")
    filePath: Optional[str] = Field(None, description="Server-assigned storage path")
    fileSize: Optional[int] = Field(None, description="File size in bytes")
    uploadedBy: Optional[str] = Field(None, description="Display name of the uploader")
    fileOriginalName: Optional[str] = Field(None, description="Original filename from the multipart upload")
    extension: Optional[str] = Field(None, description="File extension")
    createdAt: Optional[str] = Field(None, description="Creation timestamp")
    needToUpdate: Optional[bool] = Field(None, description="Whether this file is flagged for update")


class GetDefectOrTaskDetailsByNameOrUniqueKeyInput(BaseModel):
    """Model representing the input for retrieving defect or task details by name or unique key"""

    identifier: Optional[str] = Field(
        None,
        description="Name or unique key of the defect or task to retrieve details for",
    )
    projectId: Optional[uuid.UUID] = Field(
        default=None,
        description="ID of the project for which to retrieve defect or task details",
    )
    priority: Optional[str] = Field(
        None,
        description="Priority filter. Supports single or comma-separated values from Minor, Major, Blocker, Critical",
    )
    state: Optional[str] = Field(
        None,
        description="State filter. Supports single or comma-separated values from Open, Inprogress, Reopened, Closed, Rejected",
    )
    status: Optional[str] = Field(
        None,
        description="Status filter. Supports single or comma-separated status values",
    )
    createdBy: Optional[str] = Field(
        None, description="Name of the user who created the defect or task"
    )
    assignedTo: Optional[str] = Field(
        None, description="Name of the user to whom the defect or task is assigned"
    )
    assignedBy: Optional[str] = Field(
        None, description="Name of the user who assigned the defect or task"
    )

    @field_validator("state", mode="before")
    @classmethod
    def validate_state_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None
        invalid = [
            item for item in normalized.split(",") if item not in ALLOWED_DEFECT_STATES
        ]
        if invalid:
            raise ValueError(
                f"Invalid state value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_DEFECT_STATES))}"
            )
        return normalized

    @field_validator("priority", mode="before")
    @classmethod
    def validate_priority_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None
        invalid = [
            item
            for item in normalized.split(",")
            if item not in ALLOWED_DEFECT_PRIORITIES
        ]
        if invalid:
            raise ValueError(
                f"Invalid priority value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_DEFECT_PRIORITIES))}"
            )
        return normalized

    @field_validator("status", mode="before")
    @classmethod
    def validate_status_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None
        invalid = [
            item
            for item in normalized.split(",")
            if item not in ALLOWED_DEFECT_STATUSES
        ]
        if invalid:
            raise ValueError(
                f"Invalid status value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_DEFECT_STATUSES))}"
            )
        return normalized

    @field_validator("createdBy", "assignedTo", "assignedBy", mode="before")
    @classmethod
    def normalize_name_filters_csv(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_csv_filter(value)


class _ItemDetailsOutput(BaseModel):
    """Fields shared by defect, task and todo search results. Each adds its own `status`."""

    id: uuid.UUID = Field(..., description="ID of the defect or task")
    title: str = Field(..., description="Title of the defect or task")
    description: str | None = Field(
        None, description="Description of the defect or task"
    )
    priority: Optional[Literal["Minor", "Major", "Blocker", "Critical"]] = Field(
        None, description="Priority of the defect or task"
    )
    uniqueKey: Optional[str] = Field(
        None, description="Unique key of the defect or task"
    )
    state: Optional[Literal["Open", "Inprogress", "Reopened", "Closed", "Rejected"]] = (
        Field(None, description="State of the defect or task")
    )
    assignedTo: Optional[str] = Field(
        None, description="Name of the user to whom the defect or task is assigned"
    )
    assignedToUUID: Optional[str] = Field(
        None, description="UUID of the current assignee, when the backend returns it"
    )
    createdBy: Optional[str] = Field(
        None, description="Name of the user who created the defect or task"
    )
    createdAt: Optional[str] = Field(
        None, description="Creation date of the defect or task"
    )
    assignedBy: Optional[str] = Field(
        None, description="Name of the user who assigned the defect or task"
    )
    targetDate: Optional[str] = Field(
        None, description="Target date of the defect or task"
    )


class GetDefectOrTaskDetailsOutput(_ItemDetailsOutput):
    """Model representing the output for retrieving defect or task details by name or unique key"""

    status: Optional[
        Literal[
            "Assigned",
            "Planned",
            "Fix Inprogress",
            "In Review",
            "In Test",
            "Bug Reproduced",
            "Fix Failed",
            "Fixed",
            "Verified",
            "Automated",
            "Done",
            "Duplicate",
            "Not a Bug",
            "Won't Fix",
            "UnAssigned",
        ]
    ] = Field(
        None,
        description="Status of the defect or task to filter by when retrieving defect or task details",
    )


class GetUtilsWithFiltersInput(BaseModel):
    """Input for GET /utils/v1/get-all-utils/{projectId}"""

    projectId: Optional[uuid.UUID] = Field(
        None,
        description="ID of the project to retrieve utils for. Falls back to the plugin default when omitted.",
    )
    query: Optional[str] = Field(
        None, description="Search string to filter utils by name or unique key"
    )
    testMode: Optional[str] = Field(
        None,
        description="Test mode filter. Supports a single value or comma-separated values from 'Web', 'API', 'Mobile'.",
    )
    feature: Optional[str] = Field(
        None,
        description="Feature name filter. Supports a single value or comma-separated feature names.",
    )
    module: Optional[str] = Field(
        None,
        description="Module name filter. Supports a single value or comma-separated module names.",
    )
    page: int = Field(
        default=0, ge=0, description="Zero-based page number for pagination"
    )
    size: int = Field(
        default=10, ge=1, le=200, description="Number of results per page"
    )
    status: Optional[bool] = Field(
        False, description="Filter by active status. false means active (not archived)."
    )
    deleted: Optional[bool] = Field(
        False, description="Filter by deleted status. false means not deleted."
    )

    @field_validator("testMode", mode="before")
    @classmethod
    def validate_test_mode_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None
        canonical_map = {"web": "Web", "api": "API", "mobile": "Mobile", "performance": "Performance"}
        converted: list[str] = []
        invalid: list[str] = []
        for item in normalized.split(","):
            canonical = canonical_map.get(item.lower())
            if canonical is None:
                invalid.append(item)
            else:
                converted.append(canonical)
        if invalid:
            raise ValueError(
                f"Invalid testMode value(s): {', '.join(invalid)}. Allowed values: {', '.join(sorted(ALLOWED_TEST_MODES))}"
            )
        return ",".join(converted)

    @field_validator("feature", "module", mode="before")
    @classmethod
    def normalize_csv_fields(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_csv_filter(value)


class UtilOutput(BaseModel):
    """A single utility item returned by the utils list endpoint."""

    id: uuid.UUID = Field(..., description="ID of the util")
    uniqueKey: Optional[str] = Field(
        None, description="Unique key of the util, e.g. 'Util-01551'"
    )
    utilName: str = Field(..., description="Name of the util")
    testMode: Optional[str] = Field(
        None, description="Test mode of the util: Web, API, or Mobile"
    )
    module: Optional[str] = Field(None, description="Module name the util belongs to")
    feature: Optional[str] = Field(None, description="Feature name the util belongs to")
    featureId: Optional[uuid.UUID] = Field(
        None, description="UUID of the feature the util belongs to"
    )
    utilTestCaseSteps: Optional[str] = Field(
        None, description="The util's steps as one string (lines separated by \\r\\n or \\n)"
    )
    testData: Optional[str] = Field(
        None, description="JSON-encoded test data for the util"
    )
    deleted: bool = Field(default=False, description="Whether the util is deleted")
    deletedBy: Optional[str] = Field(
        None, description="Name of the user who deleted the util, if any"
    )
    fileIds: List[str] = Field(
        default_factory=list, description="List of file IDs attached to the util"
    )
    elementIds: List[str] = Field(
        default_factory=list, description="List of element IDs used by the util"
    )


class GetUtilsWithFiltersOutput(BaseModel):
    """Paginated response from the utils list endpoint."""

    content: List[UtilOutput] = Field(
        ..., description="List of utils on the current page"
    )
    totalElements: int = Field(
        ..., description="Total number of utils matching the filters"
    )
    totalPages: int = Field(..., description="Total number of pages")
    page: int = Field(..., description="Current zero-based page number")
    size: int = Field(..., description="Number of results per page")
    last: bool = Field(..., description="Whether this is the last page")


class ClaudeUtilInput(BaseModel):
    """Input model for creating a new util."""

    utilName: str = Field(..., description="Name of the util")
    testMode: Literal["Web", "API", "Mobile", "Performance"] = Field(
        ..., description="Test mode for the util"
    )
    testData: List[TestDataEntry] = Field(
        default_factory=list,
        description="Test data fields for the util. Each field can be overridden by the calling test case using the naming convention: <field>_i<N>_<util-uuid>",
    )
    utilTestCaseSteps: List[str] = Field(
        ..., description="List of test case steps for the util in autopilot format"
    )
    elements: List[ClaudeElement] = Field(
        default_factory=list,
        description="List of elements used by the util with real selectors discovered in Phase 2",
    )
    fileIds: Optional[List[str]] = Field(
        [], description="List of file IDs attached to the util"
    )
    feature: uuid.UUID = Field(..., description="Feature ID associated with the util")


class CreateUtilFromClaudeRequest(BaseModel):
    """Batch request for creating agent-authored utils — no LLM re-analysis."""

    utils: List[ClaudeUtilInput] = Field(..., description="List of utils to create")
    module: str = Field(..., description="Module name for the utils")
    projectId: Optional[uuid.UUID] = Field(
        None,
        description="Project ID for the utils. Falls back to plugin default when omitted.",
    )
    userName: str = Field(..., description="Name of the user creating the utils")
    user_id: Optional[uuid.UUID] = Field(
        None, description="ID of the user creating the utils"
    )
    token: Optional[str] = Field(None, description="Authentication token for the user")


class SavedUtilItem(BaseModel):
    """A single util item returned after creation."""

    id: uuid.UUID = Field(..., description="UUID of the created util")
    utilName: str = Field(..., description="Name of the util")
    uniqueKey: Optional[str] = Field(
        None, description="Unique key of the util, e.g. 'Util-01551'"
    )


class SaveUtilsOutput(BaseModel):
    """Response from the save_claude_utils tool."""

    created: List[SavedUtilItem] = Field(
        ..., description="List of created util items with their UUIDs"
    )
    count: int = Field(..., description="Total number of utils created")


class CreateDefectInput(BaseModel):
    """Model representing a Defect"""

    title: str = Field(..., description="Title of the defect")
    description: str = Field(..., description="Description of the defect")
    status: str | None = None
    priority: Literal["Minor", "Major", "Blocker", "Critical"] | None = Field(
        default=None,
        description="Defect priority — must be chosen from impact analysis, not left unset",
    )
    state: str | None = None
    assignedTo: str | None = Field(
        ..., description="Name of the user to whom the defect is assigned"
    )
    userId: uuid.UUID = Field(..., description="ID of the user creating the defect")
    createdBy: str | None = Field(
        ..., description="Name of the user creating the defect"
    )
    assignedBy: str | None = Field(
        default=None,
        description="Name of the user who assigned the defect — defaults to createdBy when omitted",
    )
    type: str | None = "Issue"
    effort: str | None = None
    dependency: str | None = Field(
        default=None, description="Test case unique keys which are failed. Ex: TC-89765,TC-89099"
    )
    rootCause: str | None = "Other"
    resolution: str | None = None
    targetDate: str | None = Field(
        default_factory=lambda: (datetime.now() + timedelta(days=3)).strftime(
            "%d-%m-%Y"
        )
    )
    comments: str | None = None
    testMode: Literal["Web", "CLI", "Mobile", "API"] | None = "Web"
    testType: (
        Literal["Automation", "Manual", "AI Automated", "Regression", "Other"]
     | None) = Field(
        title="Test Method",
        default="Manual",
        description="Test Method for the defect accepting only 'Automation', 'Manual', 'AI Automated', 'Regression', or 'Other'",
    )
    testMethod: str | None = "Functional +Ve"
    testPhase: str | None = "QA"
    browser: str | None = None
    environment: str | None = None
    buildNumber: str | None = None
    updatedBy: str | None = Field(
        ..., description="Name of the user updating the defect"
    )
    developedBy: str | None = Field(
        ..., description="Name of the user developing the defect"
    )
    verifiedBy: str | None = Field(
        ..., description="Name of the user verifying the defect"
    )
    automatedBy: str | None = Field(
        ..., description="Name of the user automating the defect"
    )
    reviewedBy: str | None = Field(
        ..., description="Name of the user reviewing the defect"
    )
    module: uuid.UUID = Field(..., description="Module ID associated with the defect")
    feature: uuid.UUID = Field(..., description="Feature ID associated with the defect")
    sprint: uuid.UUID | None = Field(
        default=None, description="Sprint ID associated with the defect"
    )
    story: uuid.UUID | None = Field(
        default=None, description="Story ID associated with the defect"
    )
    projectId: uuid.UUID = Field(
        ..., description="ID of the project for which the defect is being created"
    )
    companyId: uuid.UUID = Field(
        ..., description="ID of the company for which the defect is being created"
    )
    assignedToUUID: uuid.UUID = Field(..., description="UUID of the user to whom the defect is assigned")

    @model_validator(mode="after")
    def _default_assigned_by(self) -> "CreateDefectInput":
        if not self.assignedBy and self.createdBy:
            self.assignedBy = self.createdBy
        return self

class UpdateDefectInput(BaseModel):
    """Model representing the input for updating a defect"""

    id: uuid.UUID = Field(..., description="ID of the defect to be updated")
    state: Literal["Open", "Inprogress", "Reopened", "Closed", "Rejected"] | None = (
        Field(
            None,
            description="State of the defect to filter by when retrieving details",
        )
    )
    status: (
        Literal[
            "Assigned",
            "Planned",
            "Fix Inprogress",
            "In Review",
            "In Test",
            "Bug Reproduced",
            "Fix Failed",
            "Fixed",
            "Verified",
            "Automated",
            "Done",
            "Duplicate",
            "Not a Bug",
            "Won't Fix",
        ]
     | None) = Field(
        None,
        description="Status of the defect to filter by when retrieving details",
    )
    priority: Literal["Minor", "Major", "Blocker", "Critical"] | None = Field(
        None, description="Priority of the defect"
    )
    assignedTo: str | None = Field(
        None, description="Name of the user to whom the defect is assigned"
    )
    updatedBy: str | None = Field(
        ..., description="Name of the user updating the defect"
    )
    developedBy: str | None = Field(
        ..., description="Name of the user developing the defect"
    )
    verifiedBy: str | None = Field(
        ..., description="Name of the user verifying the defect"
    )
    automatedBy: str | None = Field(
        ..., description="Name of the user automating the defect"
    )
    reviewedBy: str | None = Field(
        ..., description="Name of the user reviewing the defect"
    )
    targetDate: str | None = Field(None, description="Target date of the defect")
    companyId: uuid.UUID = Field(
        ..., description="ID of the company for which the defect is being created"
    )
    userId: uuid.UUID = Field(..., description="ID of the user updating the defect")
    assignedToUUID: uuid.UUID = Field(..., description="UUID of the user to whom the defect is assigned")

class CreateDefectOutput(BaseModel):
    id: str = Field(..., description="ID of the created defect")
    title: str = Field(..., description="Title of the created defect")
    uniqueKey: str | None = Field(
        None, description="Unique key generated for the created defect"
    )

class GetDefectDescInput(BaseModel):
    id: str = Field(..., description="ID of the defect to fetch")
    title: str | None = Field(None, description="Title of the defect")
    uniqueKey: str | None  = Field(None, description="Unique key of the defect ex: DF-09876")


class GetDefectDescOutput(BaseModel):
    id: str = Field(..., description="ID of the defect to fetch")
    title: str = Field(..., description="Title of the defect")
    uniqueKey: str  = Field(..., description="Unique key of the defect ex: DF-09876")
    description: str = Field(..., description="Description or Reproducible steps of the defect")


class AddCommentToDefectOrTaskOrToDoInput(BaseModel):
    """Input for adding a comment to an existing defect / task / to-do."""

    issueId: uuid.UUID = Field(
        ...,
        description="ID (UUID) of the defect to comment on — resolve it via "
        "get_defects_with_filters if you only have the name or unique key (e.g. DF-123)",
    )
    commentText: str = Field(..., min_length=1, description="Text of the comment")
    commentedBy: str = Field(
        ...,
        description="Plain display name of the comment author (empName from "
        "get_user_details_by_id_or_email_or_unique_key) — never an email or UUID",
    )

    @field_validator("commentText")
    @classmethod
    def _non_blank_comment(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("commentText must not be blank")
        return v

    @field_validator("commentedBy")
    @classmethod
    def _plain_name(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("commentedBy is required")
        return _check_person_name(v, "commentedBy")


class GetDefectTaskToDoCommentsInput(BaseModel):
    """Model representing the input for retrieving comments of a defect, task, or todo"""

    id: uuid.UUID = Field(
        ...,
        description="ID of the defect, task, or todo for which comments will be retrieved",
    )


class GetCommentsOutput(BaseModel):
    """Model representing the output for retrieving comments of a defect, task, or todo"""

    commentText: str = Field(..., description="Text of the comment")
    commentedBy: str = Field(..., description="Name of the user who added the comment")
    commentedAt: str = Field(
        ..., description="Date and time when the comment was added"
    )


class GetHistoryOfGivenItemInput(BaseModel):
    """Input for the change history of a defect, task, or todo."""

    identifier: uuid.UUID = Field(
        ...,
        description="UUID of the defect, task, or todo — resolve it via get_defects_with_filters / "
        "get_tasks_with_filters / get_todos_with_filters if you only have a name or unique key",
    )
    itemType: Literal["defect", "task", "todo"] = Field(
        ..., description="'defect' (/api/issues) or 'task' (/api/tasks) or 'todo' (/api/todos)"
    )

    @field_validator("itemType", mode="before")
    @classmethod
    def _lower(cls, v):
        return v.lower() if isinstance(v, str) else v


class GetHistoryOfGivenItemOutput(BaseModel):
    """One field change on a defect/task/todo (from /api/{kind}/getHistory/{id}).
    Other backend fields (e.g. taskId / todoId) are passed through."""

    model_config = {"extra": "allow"}

    fieldName: str | None = Field(None, description="Field that changed, e.g. status, priority")
    oldValue: str | None = Field(None, description="Value before the change")
    newValue: str | None = Field(None, description="Value after the change")
    changedBy: str | None = Field(None, description="Display name of who made the change")
    changedAt: str | None = Field(None, description="When the change was made (ISO timestamp)")


class GetHistoryOfGivenItemByUUIDInput(BaseModel):
    """Input for the generic change history (test case, element, util, test run, module…)."""

    id: uuid.UUID = Field(
        ...,
        description="UUID of the item. If you only have a name or unique key, resolve the "
        "UUID first with the matching lookup tool (e.g. get_test_cases_with_filters, "
        "get_element_details_by_name_or_unique_key, fetch_util_details)",
    )


_MAX_CHANGES_CHARS = 2000


class GetHistoryOfGivenItemByUUIDOutput(BaseModel):
    """One audit entry (from /adminview/v1/get-transaction/{id}) for a test case, element,
    util, run, module, feature… Other backend fields are passed through."""

    model_config = {"extra": "allow"}

    updatedBy: str | None = Field(None, description="Display name of who made the change")
    updatedAt: str | None = Field(None, description="When the change was made (ISO timestamp)")
    changes: str | None = Field(
        None,
        description="Human-readable summary of what changed, e.g. \"testMethod: 'A' -> 'B'\". "
        f"Truncated to {_MAX_CHANGES_CHARS} chars — test data dumps can be huge",
    )
    referenceId: str | None = Field(None, description="UUID of the item the entry belongs to")

    @field_validator("changes", mode="before")
    @classmethod
    def _truncate(cls, v):
        if isinstance(v, str) and len(v) > _MAX_CHANGES_CHARS:
            return v[:_MAX_CHANGES_CHARS] + f"… [truncated, {len(v)} chars total]"
        return v


def _check_person_name(v: str | None, field: str) -> str | None:
    """Reject emails/UUIDs in fields the backend expects to hold a display name."""
    if v is None:
        return v
    v = v.strip()
    if "@" in v or _UUID_LIKE.match(v):
        raise ValueError(
            f"{field} must be a plain display name (empName from "
            "get_user_details_by_id_or_email_or_unique_key), never an email or UUID"
        )
    return v


def _default_comments() -> list[dict]:
    return []


def _must_be_empty_comments(v):
    """Comments can't be set at create time (the save endpoints don't accept them) —
    post them afterwards with add_comment_to_task / add_comment_to_todo."""
    if v:
        raise ValueError(
            "comments must be empty on create — add comments afterwards with "
            "add_comment_to_task / add_comment_to_todo"
        )
    return []


_TASK_PERSON_FIELDS = (
    "assignedTo", "createdBy", "assignedBy", "updatedBy",
    "developedBy", "verifiedBy", "automatedBy", "reviewedBy",
)

TASK_PRIORITIES = Literal["Minor", "Major", "Blocker", "Critical"]
TASK_STATES = Literal["Open", "Inprogress", "Reopened", "Closed", "Rejected"]
TASK_STATUSES = Literal[
    "Assigned", "Planned", "Work Started", "In Review", "In Test", "Reassigned",
    "Need Rework", "Back to Dev", "Fixed", "Verified", "Automated", "Done", "Won't Do",
]


class CreateTaskInput(BaseModel):
    """Model representing a Task"""

    title: str = Field(..., description="Title of the task")
    description: str = Field(..., description="Description of the task")
    resolution: str | None = None
    status: str | None = None
    priority: TASK_PRIORITIES | None = "Minor"
    testMode: Literal["Web", "CLI", "Mobile", "API"] = "Web"
    state: str | None = None
    projectId: uuid.UUID | None = Field(
        ..., description="ID of the project for which the task is being created"
    )
    assignedTo: str | None = Field(
        ..., description="Name of the user to whom the task is assigned"
    )
    userId: uuid.UUID | None = Field(
        ..., description="ID of the user creating the task"
    )
    createdBy: str | None = Field(
        ..., description="Name of the user creating the task"
    )
    comments: list[dict] = Field(
        default_factory=_default_comments,
        description="Always leave empty — the backend expects an empty list here; "
        "add comments after creation with add_comment_to_task",
    )
    companyId: uuid.UUID | None = Field(
        ..., description="ID of the company for which the task is being created"
    )
    assignedBy: str | None = Field(
        ..., description="Name of the user assigning the task — defaults to createdBy when null"
    )
    updatedBy: str | None = Field(
        ..., description="Name of the user updating the task"
    )
    developedBy: str | None = Field(
        ..., description="Name of the user developing the task"
    )
    verifiedBy: str | None = Field(
        ..., description="Name of the user verifying the task"
    )
    automatedBy: str | None = Field(
        ..., description="Name of the user automating the task"
    )
    reviewedBy: str | None = Field(
        ..., description="Name of the user reviewing the task"
    )
    type: str | None = "Task"
    effort: str | None = None
    dependency: str | None = None
    module: uuid.UUID | None = Field(
        ..., description="Module ID associated with the task"
    )
    feature: uuid.UUID | None = Field(
        ..., description="Feature ID associated with the task"
    )
    sprint: uuid.UUID | None = Field(
        default=None, description="Sprint ID associated with the task"
    )
    story: uuid.UUID | None = Field(
        default=None, description="Story ID associated with the task"
    )
    targetDate: str | None = Field(
        default_factory=lambda: (datetime.now() + timedelta(days=3)).strftime(
            "%d-%m-%Y"
        )
    )
    startDate: str | None = Field(
        default_factory=lambda: datetime.now().strftime("%d-%m-%Y")
    )
    assignedToUUID: uuid.UUID = Field(..., description="UUID of the user to whom the task is assigned")

    @field_validator(*_TASK_PERSON_FIELDS)
    @classmethod
    def _plain_names(cls, v, info):
        return _check_person_name(v, info.field_name)

    @field_validator("comments", mode="before")
    @classmethod
    def _empty_comments(cls, v):
        return _must_be_empty_comments(v)

    @model_validator(mode="after")
    def _default_assigned_by(self) -> "CreateTaskInput":
        if not self.assignedBy and self.createdBy:
            self.assignedBy = self.createdBy
        return self


class UpdateTaskInput(BaseModel):
    """Model representing the input for updating a task"""

    id: uuid.UUID = Field(..., description="ID of the task to be updated")
    state: TASK_STATES | None = Field(None, description="New state of the task")
    status: TASK_STATUSES | None = Field(None, description="New status of the task")
    priority: TASK_PRIORITIES | None = Field(None, description="Priority of the task")
    assignedTo: str | None = Field(
        None, description="Name of the user to whom the task is assigned"
    )
    updatedBy: str | None = Field(
        ..., description="Name of the user updating the task"
    )
    developedBy: str | None = Field(
        ..., description="Name of the user developing the task"
    )
    verifiedBy: str | None = Field(
        ..., description="Name of the user verifying the task"
    )
    automatedBy: str | None = Field(
        ..., description="Name of the user automating the task"
    )
    reviewedBy: str | None = Field(
        ..., description="Name of the user reviewing the task"
    )
    targetDate: str | None = Field(None, description="Target date of the task")
    companyId: uuid.UUID = Field(
        ..., description="ID of the company for which the task is being created"
    )
    userId: uuid.UUID = Field(..., description="ID of the user updating the task")
    assignedToUUID: uuid.UUID = Field(
        ...,
        description="UUID of the user to whom the task is assigned — when not "
        "reassigning, pass the current assignee's UUID",
    )

    @field_validator(
        "assignedTo", "updatedBy", "developedBy", "verifiedBy", "automatedBy", "reviewedBy"
    )
    @classmethod
    def _plain_names(cls, v, info):
        return _check_person_name(v, info.field_name)


class CreateToDoInput(BaseModel):
    """Model representing a ToDo"""

    title: str = Field(..., description="Title of the todo")
    description: str = Field(..., description="Description of the todo")
    resolution: str | None = None
    status: str | None = None
    priority: TASK_PRIORITIES | None = "Minor"
    state: str | None = None
    projectId: uuid.UUID | None = Field(
        ..., description="ID of the project for which the todo is being created"
    )
    assignedTo: str | None = Field(
        ..., description="Name of the user to whom the todo is assigned"
    )
    userId: uuid.UUID | None = Field(
        ..., description="ID of the user creating the todo"
    )
    createdBy: str | None = Field(
        ..., description="Name of the user creating the todo"
    )
    comments: list[dict] = Field(
        default_factory=_default_comments,
        description="Always leave empty — the backend expects an empty list here; "
        "add comments after creation with add_comment_to_todo",
    )
    companyId: uuid.UUID | None = Field(
        ..., description="ID of the company for which the todo is being created"
    )
    assignedBy: str | None = Field(
        ..., description="Name of the user assigning the todo — defaults to createdBy when null"
    )
    updatedBy: str | None = Field(
        ..., description="Name of the user updating the todo"
    )
    type: str | None = "ToDo"
    effort: str | None = None
    dependency: str | None = None
    targetDate: str | None = Field(
        default_factory=lambda: (datetime.now() + timedelta(days=3)).strftime(
            "%d-%m-%Y"
        )
    )
    startDate: str | None = Field(
        default_factory=lambda: datetime.now().strftime("%d-%m-%Y")
    )
    assignedToUUID: uuid.UUID = Field(..., description="UUID of the user to whom the todo is assigned")

    @field_validator("assignedTo", "createdBy", "assignedBy", "updatedBy")
    @classmethod
    def _plain_names(cls, v, info):
        return _check_person_name(v, info.field_name)

    @field_validator("comments", mode="before")
    @classmethod
    def _empty_comments(cls, v):
        return _must_be_empty_comments(v)

    @model_validator(mode="after")
    def _default_assigned_by(self) -> "CreateToDoInput":
        if not self.assignedBy and self.createdBy:
            self.assignedBy = self.createdBy
        return self


class CreateToDoOutput(BaseModel):
    """Model representing the output for creating a ToDo"""

    id: str = Field(..., description="ID of the created todo")
    title: str = Field(..., description="Title of the created todo")
    uniqueKey: str | None = Field(
        None, description="Unique key generated for the created todo"
    )
    status: str = Field(..., description="Status of the created todo")


class UpdateToDoInput(BaseModel):
    """Model representing the input for updating a todo"""

    id: uuid.UUID = Field(..., description="ID of the todo to be updated")
    state: TASK_STATES | None = Field(None, description="New state of the todo")
    status: TASK_STATUSES | None = Field(None, description="New status of the todo")
    priority: TASK_PRIORITIES | None = Field(None, description="Priority of the todo")
    assignedTo: str | None = Field(
        None, description="Name of the user to whom the todo is assigned"
    )
    updatedBy: str | None = Field(
        ..., description="Name of the user updating the todo"
    )
    targetDate: str | None = Field(None, description="Target date of the todo")
    companyId: uuid.UUID = Field(
        ..., description="ID of the company the todo belongs to"
    )
    userId: uuid.UUID = Field(..., description="ID of the user updating the todo")
    assignedToUUID: uuid.UUID = Field(
        ...,
        description="UUID of the user to whom the todo is assigned — when not "
        "reassigning, pass the current assignee's UUID",
    )

    @field_validator("assignedTo", "updatedBy")
    @classmethod
    def _plain_names(cls, v, info):
        return _check_person_name(v, info.field_name)


ALLOWED_TASK_STATUSES = set(TASK_STATUSES.__args__)


class GetTasksWithFiltersInput(GetDefectOrTaskDetailsByNameOrUniqueKeyInput):
    """Same filters as the defect search, but status is checked against task statuses."""

    status: Optional[str] = Field(
        None,
        description="Status filter. Single or comma-separated values from: "
        + ", ".join(TASK_STATUSES.__args__),
    )

    @field_validator("status", mode="before")
    @classmethod
    def validate_status_csv(cls, value: Optional[str]) -> Optional[str]:
        normalized = _normalize_csv_filter(value)
        if normalized is None:
            return None
        invalid = [s for s in normalized.split(",") if s not in ALLOWED_TASK_STATUSES]
        if invalid:
            raise ValueError(
                f"Invalid task status value(s): {', '.join(invalid)}. "
                f"Allowed values: {', '.join(sorted(ALLOWED_TASK_STATUSES))}"
            )
        return normalized


class GetTaskDetailsOutput(_ItemDetailsOutput):
    """Task search result — status is free text so any task status parses."""

    status: Optional[str] = Field(None, description="Status of the task")


# ------------------------------------------------------ test case / util updates ----

TEST_METHODS = Literal[
    "Functional +Ve", "Functional -Ve", "Scalability", "Performance", "Load", "Soak",
    "Security", "Vunerability", "Penatration", "Use Case", "Other",
]  # spelling matches the backend enum (UpdateTestCaseDto.testMethod) exactly

_UUID_LIKE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _check_display_name(v: str) -> str:
    v = (v or "").strip()
    if not v:
        raise ValueError("userName is required")
    if "@" in v or _UUID_LIKE.match(v):
        raise ValueError(
            "userName must be a plain display name (empName from "
            "get_user_details_by_id_or_email_or_unique_key), never an email or UUID"
        )
    return v


def _join_steps(v):
    if isinstance(v, list):
        return "\n".join(str(s) for s in v)
    return v


class UpdateTestCaseInput(BaseModel):
    """One test case update. Only the fields you set are changed.

    Element/util link lists (elements, utils, added*/removed*) are computed by the
    tool from the old vs new steps — never supply them.
    """

    id: uuid.UUID = Field(..., description="UUID of the test case to update")
    userName: str = Field(
        ..., description="Plain display name (empName) of the user making the update"
    )
    testSteps: Optional[Union[str, List[str]]] = Field(
        None,
        description="The COMPLETE new step list (one step per item, or one newline-joined "
        "string) in autopilot format. Omit to keep the current steps.",
    )
    testCaseName: Optional[str] = Field(None, min_length=3, max_length=80)
    description: Optional[str] = Field(None, min_length=3, max_length=300)
    severity: Optional[Literal["Minor", "Major", "Blocker", "Critical"]] = None
    testMethod: Optional[TEST_METHODS] = None
    setTestData: Optional[List[TestDataEntry]] = Field(
        None,
        description="Test data fields to add or change (applied to every data row). "
        "Util overrides use <field>_i<N>_<util-uuid>.",
    )
    removeTestDataFields: Optional[List[str]] = Field(
        None, description="Test data field names to remove"
    )
    fileIds: Optional[List[uuid.UUID]] = Field(
        None, description="The COMPLETE new list of attached data file IDs. Omit to keep."
    )

    @field_validator("userName")
    @classmethod
    def _user_name(cls, v: str) -> str:
        return _check_display_name(v)

    @field_validator("testSteps", mode="before")
    @classmethod
    def _steps(cls, v):
        return _join_steps(v)

    @model_validator(mode="after")
    def _something_to_update(self):
        if self.testSteps is not None and not str(self.testSteps).strip():
            raise ValueError("testSteps cannot be empty")
        if all(
            getattr(self, f) is None
            for f in (
                "testSteps", "testCaseName", "description", "severity", "testMethod",
                "setTestData", "removeTestDataFields", "fileIds",
            )
        ):
            raise ValueError("Nothing to update — set at least one field")
        return self


class UpdateUtilInput(BaseModel):
    """One util update. Identify the util by uniqueKey (preferred) or id."""

    uniqueKey: Optional[str] = Field(None, description="Util unique key, e.g. 'Util-03890'")
    id: Optional[uuid.UUID] = Field(None, description="Util UUID (as used in execute util)")
    userName: str = Field(
        ..., description="Plain display name (empName) of the user making the update"
    )
    projectId: Optional[uuid.UUID] = Field(
        None, description="Project ID. Falls back to the plugin default when omitted."
    )
    utilTestCaseSteps: Optional[Union[str, List[str]]] = Field(
        None,
        description="The COMPLETE new step list for the util. Must NOT contain "
        "'execute util' — a util can never call another util. Omit to keep.",
    )
    setTestData: Optional[List[TestDataEntry]] = Field(
        None, description="The util's default test data fields to add or change"
    )
    removeTestDataFields: Optional[List[str]] = Field(
        None, description="Util test data field names to remove"
    )
    fileIds: Optional[List[uuid.UUID]] = Field(
        None, description="The COMPLETE new list of attached data file IDs. Omit to keep."
    )

    @field_validator("userName")
    @classmethod
    def _user_name(cls, v: str) -> str:
        return _check_display_name(v)

    @field_validator("utilTestCaseSteps", mode="before")
    @classmethod
    def _steps(cls, v):
        return _join_steps(v)

    @model_validator(mode="after")
    def _validate(self):
        if not self.uniqueKey and not self.id:
            raise ValueError("Provide the util's uniqueKey or id")
        if self.utilTestCaseSteps is not None:
            if not str(self.utilTestCaseSteps).strip():
                raise ValueError("utilTestCaseSteps cannot be empty")
            if re.search(r"execute\s+util", str(self.utilTestCaseSteps), re.IGNORECASE):
                raise ValueError(
                    "A util cannot call another util — inline those steps instead of "
                    "'execute util'"
                )
        if all(
            getattr(self, f) is None
            for f in ("utilTestCaseSteps", "setTestData", "removeTestDataFields", "fileIds")
        ):
            raise ValueError("Nothing to update — set at least one field")
        return self
