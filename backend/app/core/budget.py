"""Resource admission failures shared by application steps and workers."""


class ResourceBudgetUnavailable(RuntimeError):
    """An operation cannot proceed within its current resource limits."""
