import pytest
from flask import Flask

from src.api.utils.errors import AppError, ErrorCode
from src.api.routes.uploads import (   # adjust path
    validate_create_upload,
    validate_update_upload,
    parse_date_param,
)


@pytest.fixture
def valid_payload():
    return {'filename': 'data.csv', 'file_type': 'csv'}


def assert_invalid(exc_info, message_contains):
    err = exc_info.value
    assert err.code == ErrorCode.INVALID_VALUE
    assert err.status_code == 400
    assert message_contains in err.message


# --------------------------------------------------------------------------
# validate_create_upload
# --------------------------------------------------------------------------

class TestValidateCreateUpload:

    def test_minimal_payload_gets_defaults(self, valid_payload):
        result = validate_create_upload(valid_payload)
        assert result == {
            'filename': 'data.csv',
            'file_type': 'csv',
            'row_count': 0,
            'column_count': 0,
        }

    def test_all_fields_pass_through(self):
        payload = {
            'filename': 'a.csv',
            'file_type': 'csv',
            'original_filename': 'Original.csv',
            'row_count': 10,
            'column_count': 3,
            'columns': ['a', 'b', 'c'],
        }
        assert validate_create_upload(payload) == payload

    def test_strings_are_stripped(self):
        result = validate_create_upload({
            'filename': '  data.csv  ',
            'file_type': '\tcsv\n',
            'original_filename': '  Orig.csv ',
        })
        assert result['filename'] == 'data.csv'
        assert result['file_type'] == 'csv'
        assert result['original_filename'] == 'Orig.csv'

    def test_unknown_keys_are_dropped(self, valid_payload):
        valid_payload['evil'] = 'x'
        assert 'evil' not in validate_create_upload(valid_payload)

    def test_explicit_zero_is_preserved(self, valid_payload):
        valid_payload['row_count'] = 0
        assert validate_create_upload(valid_payload)['row_count'] == 0

    def test_null_optional_counts_fall_back_to_default(self, valid_payload):
        valid_payload.update(row_count=None, column_count=None)
        result = validate_create_upload(valid_payload)
        assert result['row_count'] == 0
        assert result['column_count'] == 0

    def test_does_not_mutate_input(self, valid_payload):
        original = dict(valid_payload)
        validate_create_upload(valid_payload)
        assert valid_payload == original

    @pytest.mark.parametrize('field', ['filename', 'file_type'])
    def test_missing_required_field(self, valid_payload, field):
        del valid_payload[field]
        with pytest.raises(AppError) as exc:
            validate_create_upload(valid_payload)
        assert_invalid(exc, f'{field} is required')

    @pytest.mark.parametrize('field', ['filename', 'file_type'])
    def test_null_required_field(self, valid_payload, field):
        valid_payload[field] = None
        with pytest.raises(AppError) as exc:
            validate_create_upload(valid_payload)
        assert_invalid(exc, f'{field} is required')

    @pytest.mark.parametrize('blank', ['', '   ', '\t\n'])
    @pytest.mark.parametrize('field', ['filename', 'file_type'])
    def test_blank_required_string(self, valid_payload, field, blank):
        valid_payload[field] = blank
        with pytest.raises(AppError) as exc:
            validate_create_upload(valid_payload)
        assert_invalid(exc, f'{field} cannot be empty')

    def test_blank_optional_original_filename_rejected(self, valid_payload):
        valid_payload['original_filename'] = '  '
        with pytest.raises(AppError) as exc:
            validate_create_upload(valid_payload)
        assert_invalid(exc, 'original_filename cannot be empty')

    @pytest.mark.parametrize('field', ['row_count', 'column_count'])
    def test_negative_count_rejected(self, valid_payload, field):
        valid_payload[field] = -1
        with pytest.raises(AppError) as exc:
            validate_create_upload(valid_payload)
        assert_invalid(exc, field)

    @pytest.mark.parametrize('bad', ['ten', 1.5, [], {}])
    @pytest.mark.parametrize('field', ['row_count', 'column_count'])
    def test_non_integer_count_rejected(self, valid_payload, field, bad):
        valid_payload[field] = bad
        with pytest.raises(AppError) as exc:
            validate_create_upload(valid_payload)
        assert_invalid(exc, field)

    def test_first_error_is_reported_when_multiple(self):
        # validation order is filename -> file_type -> ...
        with pytest.raises(AppError) as exc:
            validate_create_upload({'row_count': -5})
        assert_invalid(exc, 'filename is required')

    # --- documented gaps: flip these once the behavior is tightened ---

    @pytest.mark.xfail(strict=True, reason="strip_string passes non-strings through")
    def test_non_string_filename_rejected(self, valid_payload):
        valid_payload['filename'] = 123
        with pytest.raises(AppError):
            validate_create_upload(valid_payload)

    @pytest.mark.xfail(strict=True, reason="columns has no type check")
    def test_non_list_columns_rejected(self, valid_payload):
        valid_payload['columns'] = 42
        with pytest.raises(AppError):
            validate_create_upload(valid_payload)

    @pytest.mark.xfail(strict=True, reason="data.keys() is called before type check")
    def test_non_dict_body_raises_app_error(self):
        with pytest.raises(AppError):
            validate_create_upload(['not', 'a', 'dict'])


# --------------------------------------------------------------------------
# validate_update_upload
# --------------------------------------------------------------------------

class TestValidateUpdateUpload:

    def test_single_field_update_returns_only_that_field(self):
        assert validate_update_upload({'filename': ' new.csv '}) == {'filename': 'new.csv'}

    def test_no_defaults_applied(self):
        result = validate_update_upload({'filename': 'x.csv'})
        assert 'row_count' not in result
        assert 'column_count' not in result

    def test_zero_counts_count_as_a_provided_field(self):
        assert validate_update_upload({'row_count': 0}) == {'row_count': 0}

    @pytest.mark.parametrize('payload', [
        {},
        {'unknown': 'x'},
        {'filename': None},
        {'filename': None, 'row_count': None},
    ])
    def test_requires_at_least_one_updatable_field(self, payload):
        with pytest.raises(AppError) as exc:
            validate_update_upload(payload)
        assert_invalid(exc, 'At least one updatable field is required')

    def test_blank_string_rejected(self):
        with pytest.raises(AppError) as exc:
            validate_update_upload({'filename': '   '})
        assert_invalid(exc, 'filename cannot be empty')

    def test_negative_count_rejected(self):
        with pytest.raises(AppError) as exc:
            validate_update_upload({'row_count': -1})
        assert_invalid(exc, 'row_count')

    def test_unknown_keys_dropped(self):
        result = validate_update_upload({'filename': 'a.csv', 'evil': 1})
        assert result == {'filename': 'a.csv'}


# --------------------------------------------------------------------------
# parse_date_param
# --------------------------------------------------------------------------

@pytest.fixture
def app():
    return Flask(__name__)


class TestParseDateParam:

    def test_missing_returns_none(self, app):
        with app.test_request_context('/'):
            assert parse_date_param('start_date') is None

    def test_empty_returns_none(self, app):
        with app.test_request_context('/?start_date='):
            assert parse_date_param('start_date') is None

    def test_date_only(self, app):
        from datetime import datetime
        with app.test_request_context('/?start_date=2024-01-15'):
            assert parse_date_param('start_date') == datetime(2024, 1, 15)

    def test_datetime_with_time(self, app):
        from datetime import datetime
        with app.test_request_context('/?end_date=2024-01-15T10:30:00'):
            assert parse_date_param('end_date') == datetime(2024, 1, 15, 10, 30)

    def test_invalid_raises_with_field(self, app):
        with app.test_request_context('/?start_date=yesterday'):
            with pytest.raises(AppError) as exc:
                parse_date_param('start_date')
        assert exc.value.code == ErrorCode.INVALID_VALUE
        assert exc.value.field == 'start_date'
        assert 'ISO 8601' in exc.value.message