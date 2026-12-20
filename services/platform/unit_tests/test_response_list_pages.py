from unittest.mock import Mock, patch

import pytest
from sqlalchemy.dialects import postgresql

from talos.modules.response_spaces.application.list_pages import list_page
from talos.shared.errors import DomainError


@pytest.mark.parametrize(
    "resource", ["spaces", "triggers", "issues", "events", "triage", "evidence", "linked-events"]
)
def test_search_is_scoped_and_bounded_before_fetch(resource):
    db = Mock()
    db.scalar.return_value = 42
    db.scalars.return_value.all.return_value = []
    db.execute.return_value.all.return_value = []
    with (
        patch(
            "talos.modules.response_spaces.application.list_pages.current_user_id",
            return_value="owner",
        ),
        patch("talos.modules.response_spaces.application.list_pages.read_space"),
        patch("talos.modules.response_spaces.application.issues.issue"),
    ):
        result = list_page(
            db, resource, space_id="space", issue_id="issue", query="50%_test", offset=20, limit=20
        )
    query = db.scalars.call_args.args[0]
    sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "owner_user_id = 'owner'" in sql
    assert "LIMIT 20 OFFSET 20" in sql
    assert "ILIKE" in sql
    if resource != "spaces":
        assert "space_id = 'space'" in sql
    assert result["total"] == 42
    assert result["next_offset"] == 40


def test_invalid_page_rejected_before_database_access():
    db = Mock()
    with pytest.raises(DomainError):
        list_page(db, "issues", offset=-1)
    db.scalar.assert_not_called()


def test_whitelisted_sort_is_applied_before_pagination():
    db = Mock()
    db.scalar.return_value = 5
    db.scalars.return_value.all.return_value = []
    db.execute.return_value.all.return_value = []
    with (
        patch(
            "talos.modules.response_spaces.application.list_pages.current_user_id",
            return_value="owner",
        ),
        patch("talos.modules.response_spaces.application.list_pages.read_space"),
    ):
        result = list_page(db, "issues", space_id="space", sort="title", order="asc", limit=20)
    query = db.scalars.call_args.args[0]
    sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "ORDER BY response_issues.title ASC" in sql
    assert "LIMIT 20" in sql
    assert result["sort"] == "title"
    assert result["order"] == "asc"


@pytest.mark.parametrize("kwargs", [{"sort": "owner_user_id"}, {"order": "sideways"}])
def test_unknown_sort_or_order_rejected_before_database_access(kwargs):
    db = Mock()
    with pytest.raises(DomainError):
        list_page(db, "issues", **kwargs)
    db.scalar.assert_not_called()
    db.scalars.assert_not_called()
