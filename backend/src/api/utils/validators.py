from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar
from dataclasses import dataclass

from src.utils.logging import ContextLogger

logger = ContextLogger(__name__)


@dataclass
class ValidationError:
    """Represents a validation error."""
    field: str
    message: str
    code: str = "invalid"


@dataclass
class ValidationResult:
    """Result of validation operation."""
    is_valid: bool
    value: Any = None
    error: Optional[ValidationError] = None

    @classmethod
    def success(cls, value: Any) -> 'ValidationResult':
        return cls(is_valid=True, value=value)

    @classmethod
    def failure(cls, field: str, message: str, code: str = "invalid") -> 'ValidationResult':
        return cls(is_valid=False, error=ValidationError(field, message, code))


class FieldValidator:
    """Chainable field validator."""

    def __init__(self, field_name: str, value: Any):
        self.field_name = field_name
        self.value = value
        self.errors: List[ValidationError] = []
        self._stopped = False

    def required(self) -> 'FieldValidator':
        """Check if field is present and not None."""
        if not self._stopped and self.value is None:
            self.errors.append(ValidationError(self.field_name, f"{self.field_name} is required", "required"))
            self._stopped = True
        return self

    def optional(self) -> 'FieldValidator':
        """Mark field as optional - stop validation chain if None."""
        if self.value is None:
            self._stopped = True
        return self

    def is_type(self, expected_type: type, type_name: str = None) -> 'FieldValidator':
        """Validate value is of expected type."""
        if self._stopped:
            return self
        type_name = type_name or expected_type.__name__
        if not isinstance(self.value, expected_type):
            self.errors.append(ValidationError(
                self.field_name,
                f"{self.field_name} must be a {type_name}",
                "type_error"
            ))
            self._stopped = True
        return self

    def in_range(self, min_val: Optional[float] = None, max_val: Optional[float] = None) -> 'FieldValidator':
        """Validate numeric value is within range."""
        if self._stopped:
            return self
        if min_val is not None and self.value < min_val:
            self.errors.append(ValidationError(
                self.field_name,
                f"{self.field_name} must be at least {min_val}",
                "min_value"
            ))
        elif max_val is not None and self.value > max_val:
            self.errors.append(ValidationError(
                self.field_name,
                f"{self.field_name} must be at most {max_val}",
                "max_value"
            ))
        return self

    def in_set(self, allowed_values: set, case_insensitive: bool = False) -> 'FieldValidator':
        """Validate value is in a set of allowed values."""
        if self._stopped:
            return self
        
        check_value = self.value
        check_set = allowed_values
        
        if case_insensitive and isinstance(self.value, str):
            check_value = self.value.lower()
            check_set = {v.lower() if isinstance(v, str) else v for v in allowed_values}
        
        if check_value not in check_set:
            allowed_list = ', '.join(str(v) for v in sorted(allowed_values))
            self.errors.append(ValidationError(
                self.field_name,
                f"{self.field_name} must be one of: {allowed_list}",
                "not_in_set"
            ))
            self._stopped = True
        
        return self

    def transform(self, transformer: Callable[[Any], Any], error_message: str = None) -> 'FieldValidator':
        """Transform value using provided function."""
        if self._stopped:
            return self
        try:
            self.value = transformer(self.value)
        except (ValueError, TypeError) as e:
            # Log the original exception since it's replaced by a user-friendly message
            logger.debug(
                f"Transform failed for '{self.field_name}': "
                f"{type(e).__name__}: {e} (raw value: {self.value!r})"
            )
            message = error_message or f"Invalid {self.field_name} format"
            self.errors.append(ValidationError(self.field_name, message, "transform_error"))
            self._stopped = True
        return self

    def is_valid(self) -> bool:
        return len(self.errors) == 0

    def integer(self, min_val: Optional[int] = None, max_val: Optional[int] = None) -> 'FieldValidator':
        """Validate value is an integer (bools rejected), optionally bounded."""
        if self._stopped:
            return self
        if isinstance(self.value, bool) or not isinstance(self.value, int):
            self.errors.append(ValidationError(
                self.field_name, f"{self.field_name} must be an integer", "type_error"))
            self._stopped = True
            return self
        return self.in_range(min_val, max_val)

    def get_result(self) -> ValidationResult:
        if self.errors:
            return ValidationResult.failure(
                self.errors[0].field,
                self.errors[0].message,
                self.errors[0].code
            )
        return ValidationResult.success(self.value)

    def as_bool(self) -> 'FieldValidator':
        """Parse field as boolean. An unrecognised value is a validation error."""
        return self.transform(
            parse_bool_from_string,
            f"{self.field_name} must be a boolean (true or false)",
        )

    def strip_string(self) -> 'FieldValidator':
        """Require a string, strip surrounding whitespace, reject if empty.

        None is left untouched so .optional()/.required() keep control of
        missing values. Any other non-string fails with a type_error,
        the same error is_type(str, "string") produces.
        """
        if self._stopped or self.value is None:
            return self
        self.is_type(str, "string")
        if self._stopped:
            return self
        self.value = self.value.strip()
        if not self.value:
            self.errors.append(ValidationError(
                self.field_name,
                f"{self.field_name} cannot be empty",
                "empty_string"
            ))
            self._stopped = True
        return self


class RequestValidator:
    """Validate request data with fluent interface."""

    def __init__(self, data: Dict[str, Any]):
        self.data = data or {}
        self.validated: Dict[str, Any] = {}
        self.errors: List[ValidationError] = []

    def field(self, field_name: str) -> FieldValidator:
        """Start validating a field."""
        return FieldValidator(field_name, self.data.get(field_name))

    def validate_field(self, field_name: str, validator: FieldValidator) -> 'RequestValidator':
        """Add validated field to results."""
        result = validator.get_result()
        if result.is_valid:
            if result.value is not None:
                self.validated[field_name] = result.value
        else:
            self.errors.append(result.error)
        return self

    def is_valid(self) -> bool:
        return len(self.errors) == 0

    def get_errors(self) -> List[Dict[str, str]]:
        return [{"field": e.field, "message": e.message, "code": e.code} for e in self.errors]

    def first_error_message(self) -> Optional[str]:
        return self.errors[0].message if self.errors else None


# Common transformers
def parse_date(value: str) -> datetime:
    """Parse ISO format date string."""
    return datetime.fromisoformat(value)


def parse_float(value: Any) -> float:
    """Parse value as float."""
    return float(value)


def parse_int(value: Any) -> int:
    """Parse value as integer."""
    return int(value)


# Common validators for receipts
def validate_confidence(value: Any) -> ValidationResult:
    """Validate confidence score."""
    validator = FieldValidator("confidence", value).optional().is_type(int).in_range(0, 3)
    return validator.get_result()


def validate_amount(value: Any) -> ValidationResult:
    """Validate receipt amount."""
    validator = FieldValidator("amount", value).optional().transform(parse_float, "Invalid amount format")
    return validator.get_result()


def validate_receipt_date(value: Any) -> ValidationResult:
    """Validate receipt date."""
    validator = FieldValidator("date", value).optional().transform(parse_date, "Invalid date format. Use YYYY-MM-DD")
    return validator.get_result()


def validate_pagination(args: Dict) -> Tuple[bool, Dict, Optional[str]]:
    """Validate common pagination parameters."""
    validator = RequestValidator(args)

    limit_validator = validator.field("limit").optional().transform(parse_int).in_range(1, 500)
    offset_validator = validator.field("offset").optional().transform(parse_int).in_range(0)

    validator.validate_field("limit", limit_validator)
    validator.validate_field("offset", offset_validator)

    if not validator.is_valid():
        return False, {}, validator.first_error_message()

    return True, {
        "limit": validator.validated.get("limit", 50),
        "offset": validator.validated.get("offset", 0)
    }, None


_TRUE_STRINGS = frozenset({'true', 't', '1', 'yes', 'y', 'on'})
_FALSE_STRINGS = frozenset({'false', 'f', '0', 'no', 'n', 'off', ''})


def parse_bool_from_string(value: Any) -> Optional[bool]:
    """
    Parse boolean from string representation.

    None stays None and real bools pass through. Strings are matched
    case-insensitively, ignoring surrounding whitespace. The empty string
    is False (what `?flag=` has always meant here).

    Raises:
        ValueError: for a string that is not a recognised spelling, so that
            a typo is not silently read as False. Inside a validator chain
            use FieldValidator.as_bool(), which turns this into a
            ValidationError.

    Non-string, non-bool values fall back to truthiness.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalised = value.strip().lower()
        if normalised in _TRUE_STRINGS:
            return True
        if normalised in _FALSE_STRINGS:
            return False
        raise ValueError(f"Unrecognised boolean value: {value!r}")
    return bool(value)


def validate_positive_int(field_name: str, value: Any) -> ValidationResult:
    """Validate a positive integer field."""
    validator = FieldValidator(field_name, value).optional().transform(parse_int).in_range(min_val=1)
    return validator.get_result()


def validate_id_filters(validator: RequestValidator, args: dict, id_fields: List[str]) -> RequestValidator:
    """Validate multiple ID filter fields."""
    for field in id_fields:
        if field in args:
            validator.validate_field(field,
                validator.field(field).optional().transform(parse_int).in_range(min_val=1))
    return validator


def validate_boolean_fields(validator: RequestValidator, data: dict, field_names: List[str]) -> RequestValidator:
    """Validate multiple boolean fields at once."""
    for field in field_names:
        if field in data:
            # Built from `data`, not validator.field(): callers may pass a
            # different mapping from the one the validator was created with.
            validator.validate_field(
                field, FieldValidator(field, data[field]).optional().as_bool())
    return validator


def add_string_filters(validated: dict, args: dict, field_names: List[str]) -> dict:
    """Add string filter fields directly to validated data."""
    for field in field_names:
        if field in args and args[field]:
            validated[field] = args[field]
    return validated

def validate_sort_params(
    args: dict,
    allowed_fields: set[str],
    default_field: str|None = None,
    default_dir: str = 'desc'
) -> Tuple[bool, dict, Optional[str]]:
    """Validate sort parameters using fluent validators."""
    validator = RequestValidator(args)
    
    validator.validate_field('sort_by',
        validator.field('sort_by').optional().in_set(allowed_fields))
    
    validator.validate_field('sort_dir',
        validator.field('sort_dir').optional().in_set({'asc', 'desc'}, case_insensitive=True))
    
    if not validator.is_valid():
        return False, {}, validator.first_error_message()
    
    return True, {
        'sort_by': validator.validated.get('sort_by', default_field),
        'sort_dir': validator.validated.get('sort_dir', default_dir).lower()
    }, None

def require_at_least_one(data: dict, field_names: List[str], error_message: str = None) -> Optional[str]:
    """Validate that at least one of the specified fields is present."""
    if not any(data.get(field) is not None for field in field_names):
        if error_message:
            return error_message
        fields = ', '.join(field_names)
        return f'At least one of {fields} is required'
    return None


def validate_date_range_filters(
    args: dict,
    start_date_field: str = 'start_date',
    end_date_field: str = 'end_date'
) -> Tuple[bool, dict, Optional[str]]:
    """Validate date range filter parameters."""
    validator = RequestValidator(args)

    validator.validate_field(start_date_field,
        validator.field(start_date_field).optional().transform(
            parse_date, f'Invalid {start_date_field} format. Use YYYY-MM-DD'))

    validator.validate_field(end_date_field,
        validator.field(end_date_field).optional().transform(
            parse_date, f'Invalid {end_date_field} format. Use YYYY-MM-DD'))

    if not validator.is_valid():
        return False, {}, validator.first_error_message()

    return True, validator.validated, None


def apply_defaults(data: dict, defaults: dict) -> dict:
    """Apply default values for missing keys."""
    for key, default_value in defaults.items():
        data.setdefault(key, default_value)
    return data


def validate_single_field(
    field_name: str,
    value: Any,
    required: bool = False,
    field_type: type = None,
    transformer: Callable = None,
    min_val: Optional[float] = None,
    max_val: Optional[float] = None,
    error_message: str = None
) -> ValidationResult:
    """
    Validate a single field with common options.
    
    Simplifies validation for single fields without needing RequestValidator.
    """
    validator = FieldValidator(field_name, value)

    if required:
        validator.required()
    else:
        validator.optional()

    if validator._stopped:
        return validator.get_result()

    if field_type:
        validator.is_type(field_type)

    if transformer:
        validator.transform(transformer, error_message)

    if min_val is not None or max_val is not None:
        validator.in_range(min_val, max_val)

    return validator.get_result()

