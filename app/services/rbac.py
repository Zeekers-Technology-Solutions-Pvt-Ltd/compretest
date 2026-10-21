"""Org-vs-manager query scoping.

Every admin-facing listing today filters `WHERE owner_id = current_user.id`
(one query per Quiz/Question/Group/TestAssignment router). That's exactly
right for a Manager -- see UserRole.MANAGER in app/models/user.py -- but an
org-wide Admin should see every row across every manager in their
organization instead, and a Super Admin should see every row on the
platform regardless of organization. `scope_owned()` is the one place that
distinction lives, so swapping an existing
`.filter(Model.owner_id == current_user.id)` for
`scope_owned(query, Model, current_user)` is the whole migration for any
given endpoint.
"""
from typing import Optional

from fastapi import Query

from app.models.user import User, UserRole


class PlatformScope:
    """Which slice of the platform a Super Admin is looking at.

    Only ever consulted for role == 'super_admin' -- an org Admin or
    Manager is always pinned to their own organization/rows no matter
    what these query params say, so passing a scope through a shared
    endpoint can never widen a lesser role's visibility.

    - neither set          -> every row on the platform (the default:
                              "manage all organizations" in one list)
    - organization_id=<id> -> drill into one organization
    - public=true          -> only org-less rows, i.e. the public exam
                              catalog's own quizzes/questions (see
                              app/models/exam.py and the audience ==
                              'public_catalog' quizzes in
                              app/routers/exams.py)
    """

    def __init__(
        self,
        organization_id: Optional[int] = Query(
            None, description="Super Admin only -- limit results to one organization"
        ),
        public: bool = Query(
            False, description="Super Admin only -- limit results to public-catalog (org-less) content"
        ),
    ):
        self.organization_id = organization_id
        self.public = public


def scope_owned(query, model, current_user: User, scope: Optional[PlatformScope] = None):
    """Apply the correct visibility filter for `model` (must have both an
    `owner_id` and an `organization_id` column -- Quiz, Question, Group,
    TestAssignment) given who's asking.

    - role == super_admin -> every row on the platform, optionally narrowed
                             by `scope` (see PlatformScope above)
    - role == admin       -> every row in their organization
                             (model.organization_id == current_user.organization_id)
    - role == manager     -> only rows they personally own
                             (model.owner_id == current_user.id)
    """
    if current_user.role == UserRole.SUPER_ADMIN:
        if scope is not None and scope.public:
            return query.filter(model.organization_id.is_(None))
        if scope is not None and scope.organization_id is not None:
            return query.filter(model.organization_id == scope.organization_id)
        return query
    if current_user.role == UserRole.ADMIN:
        return query.filter(model.organization_id == current_user.organization_id)
    return query.filter(model.owner_id == current_user.id)


def scope_students(query, current_user: User, scope: Optional[PlatformScope] = None):
    """Same idea, for listing User rows instead of owned content.

    - role == super_admin -> every user on the platform, optionally
                             narrowed by `scope` -- `public=true` here
                             means self-registered accounts, the ones with
                             no organization_id at all
    - role == admin       -> every user in their organization
    - role == manager     -> only students reachable through something this
                             manager owns -- callers should join through
                             GroupMember/TestAssignment/QuizAttempt filtered
                             by owner_id == current_user.id rather than call
                             this helper, since "owned" there spans four
                             tables; this branch is a no-op so a caller that
                             forgets isn't silently widened.
    """
    if current_user.role == UserRole.SUPER_ADMIN:
        if scope is not None and scope.public:
            return query.filter(User.organization_id.is_(None))
        if scope is not None and scope.organization_id is not None:
            return query.filter(User.organization_id == scope.organization_id)
        return query
    if current_user.role == UserRole.ADMIN:
        return query.filter(User.organization_id == current_user.organization_id)
    return query
