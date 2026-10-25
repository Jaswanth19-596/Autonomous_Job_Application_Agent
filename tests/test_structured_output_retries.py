"""Exercise structured-output recovery in every node without external calls."""

from contextlib import ExitStack
import inspect
import unittest
from unittest.mock import AsyncMock, Mock, patch

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import ValidationError

from workflow_nodes import application_nodes
from workflow_nodes import job_nodes
from custom_exceptions.exceptions import StructuredOutputError
from models.schemas import (
    ApplicationResult,
    ApplicationUrlResolutionResult,
    ApplicationVerificationDecision,
    AuthenticationResult,
    JobDetailsModel,
)


CASES = (
    (application_nodes, "resolve_application_url", ApplicationUrlResolutionResult,
     {"result": {"action": "REQUIRES_LOGIN", "login_page_url": "https://example.com/login", "login_message": "Sign in"}},
     {"result": {"action": "REQUIRES_LOGIN"}}, "resolution_phase", "REQUIRES_LOGIN"),
    (application_nodes, "perform_login", AuthenticationResult,
     {"is_logged_in": False, "logged_in_url": "https://example.com/login", "message": "Manual sign-in needed"},
     {"is_logged_in": False}, "login_phase", "REQUIRES_HUMAN"),
    (application_nodes, "submit_job_application", ApplicationResult,
     {"decision": {"action": "SKIP_JOB", "reason": "Job closed"}},
     {"decision": {"action": "REQUIRES_LOGIN"}}, "job_application_phase", "NOT_APPLIED"),
    (application_nodes, "verify_job_status", ApplicationVerificationDecision,
     {"decision": {"action": "Not Applied", "reason_for_not_applied": "No confirmation"}},
     {"decision": {"action": "Not Applied"}}, "verification_phase", "NOT_APPLIED"),
    (job_nodes, "extract_job_details", JobDetailsModel,
     {"title": "Engineer"}, {"title": ["invalid-input-marker"]}, "job_details", None),
)


async def direct_progress(_node, _activity, pending):
    return await pending


class StructuredOutputRetryTests(unittest.IsolatedAsyncioTestCase):
    def prepare(self, case, outcomes):
        module, name, schema, valid, invalid, key, expected = case
        state = {"job_url": "https://example.com/job", "user_profile": {}}
        for messages_key in (
            "resolve_application_url_messages", "perform_login_messages",
            "submit_job_application_messages", "verify_job_status_messages",
        ):
            state[messages_key] = [SystemMessage(content="Instructions"), HumanMessage(content="Page evidence")]

        browser = Mock(ainvoke=AsyncMock(return_value=AIMessage(content="Browser evidence")))
        structured = Mock(ainvoke=AsyncMock(side_effect=outcomes))
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(module, "get_custom_model_with_tools", AsyncMock(return_value=browser)))
        stack.enter_context(patch.object(module, "get_custom_structured_model", return_value=structured))
        stack.enter_context(patch.object(module, "await_with_progress", side_effect=direct_progress))
        stack.enter_context(patch.object(module, "load_prompt", return_value="Evidence instructions"))
        stack.enter_context(patch.object(module, "logger"))
        stack.enter_context(patch.object(module, "log_node_stage"))
        if module is application_nodes:
            stack.enter_context(patch.object(module, "load_profile", return_value={}))
            stack.enter_context(patch.object(module, "application_answer_source", return_value={}))
        else:
            stack.enter_context(patch.object(module, "_get_page_text_via_chrome", AsyncMock(return_value="Job page evidence")))
        return inspect.unwrap(getattr(module, name)), state, structured

    def validation_error(self, case):
        schema, invalid = case[2], case[4]
        try:
            schema.model_validate(invalid)
        except ValidationError as error:
            return error
        self.fail("The test payload must fail real schema validation")

    def assert_result(self, case, result, valid):
        key, expected = case[5:]
        self.assertEqual(result[key], valid if expected is None else expected)

    def correction(self, model, call_index=1):
        message = model.ainvoke.call_args_list[call_index].args[0][-1]
        return message.content if isinstance(message, HumanMessage) else message["content"]

    async def test_success_stops_immediately_and_preserves_node_result(self):
        for case in CASES:
            with self.subTest(node=case[1]):
                valid = case[2].model_validate(case[3])
                node, state, model = self.prepare(case, [valid])
                self.assert_result(case, await node(state), valid)
                self.assertEqual(model.ainvoke.await_count, 1)

    async def test_missing_tool_call_adds_tool_specific_instructions(self):
        for case in CASES:
            with self.subTest(node=case[1]):
                valid = case[2].model_validate(case[3])
                node, state, model = self.prepare(case, [None, valid])
                self.assert_result(case, await node(state), valid)
                self.assertEqual(model.ainvoke.await_count, 2)
                feedback = self.correction(model)
                self.assertIn(f"Call the {case[2].__name__} tool", feedback)
                self.assertIn("Do not return the JSON as ordinary response text", feedback)

    async def test_validation_feedback_contains_each_field_path_and_error(self):
        for case in CASES:
            with self.subTest(node=case[1]):
                valid = case[2].model_validate(case[3])
                error = self.validation_error(case)
                node, state, model = self.prepare(case, [error, valid])
                self.assert_result(case, await node(state), valid)
                self.assertEqual(model.ainvoke.await_count, 2)
                feedback = self.correction(model)
                for issue in error.errors(include_input=False, include_url=False):
                    self.assertIn(f"{'.'.join(map(str, issue['loc']))}: {issue['msg']}", feedback)
                self.assertIn(f"Call the {case[2].__name__} tool", feedback)
                self.assertNotIn("invalid-input-marker", feedback)
                self.assertNotIn("https://errors.pydantic.dev", feedback)

    async def test_missing_output_exhausts_exactly_three_attempts(self):
        for case in CASES:
            with self.subTest(node=case[1]):
                node, state, model = self.prepare(case, [None] * 3)
                with self.assertRaises(StructuredOutputError):
                    await node(state)
                self.assertEqual(model.ainvoke.await_count, 3)

    async def test_mixed_failures_can_recover_on_the_last_attempt(self):
        for case in CASES:
            with self.subTest(node=case[1]):
                valid = case[2].model_validate(case[3])
                node, state, model = self.prepare(case, [None, self.validation_error(case), valid])
                self.assert_result(case, await node(state), valid)
                self.assertEqual(model.ainvoke.await_count, 3)
                self.assertIn("failed validation", self.correction(model, call_index=2))

    async def test_validation_errors_exhaust_exactly_three_attempts(self):
        for case in CASES:
            with self.subTest(node=case[1]):
                node, state, model = self.prepare(case, [self.validation_error(case)] * 3)
                with self.assertRaises(StructuredOutputError):
                    await node(state)
                self.assertEqual(model.ainvoke.await_count, 3)

    async def test_unrelated_errors_are_not_retried(self):
        for case in CASES:
            with self.subTest(node=case[1]):
                node, state, model = self.prepare(case, [RuntimeError("Provider unavailable")])
                with self.assertRaisesRegex(RuntimeError, "Provider unavailable"):
                    await node(state)
                self.assertEqual(model.ainvoke.await_count, 1)


if __name__ == "__main__":
    unittest.main()
