"""Expected domain failures, safe to expose without stack traces or credentials."""


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ModuleNotImplemented(AppError):
    def __init__(self, owner: str, feature: str):
        super().__init__("module_not_implemented", f"{feature} is assigned to {owner}.", 501)


class BudgetExceeded(AppError):
    def __init__(self, resource: str):
        super().__init__("budget_exhausted", f"Case {resource} budget exhausted.", 409)
