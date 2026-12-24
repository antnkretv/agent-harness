"""What a run goes by: places and steps with the settings of the project, and the values their expressions take."""

from collections.abc import Callable, Mapping
from typing import Any

from core.config.effective import Config
from core.context import git
from core.registry.declarations import Extension, Owner

from ..definition import data
from ..definition.expressions import paths
from ..definition.inputs import input_problem
from ..definition.places import Way, section, stage_of, ways
from ..definition.values import ExpressionError, Functions, Roots, holds, now, render
from ..messages import msg
from .state import Run, StepRun, Visit


class Scope:
    """Files of a run with the present config of the project."""

    def __init__(self, config: Config, workflow: Owner, run: Run, now: Callable[[], str] = now) -> None:
        self.config = config
        self.workflow = workflow
        self.run = run
        self.changes = section(config.values.tree, workflow.id)
        self.places = ways(workflow.data["stages"], self.changes)
        self.data = data.declared(config, workflow)
        self._now = now

    @property
    def base(self) -> str:
        """Branch the diff of the run is counted from."""
        found: str | None = self.kind("base")
        return found or git.base_branch(self.config)

    @property
    def ids(self) -> list[str]:
        """Ids of the places in their order."""
        return [way.item["id"] for way in self.places]

    def kind(self, kind: str) -> Any:
        """Returns the value of the data the engine itself understands."""
        name = self.kind_name(kind)
        return self.run.data.get(name) if name else None

    def kind_name(self, kind: str) -> str | None:
        """Returns the name of the data of a kind."""
        return next((name for name, spec in self.data.items() if spec.get("kind") == kind), None)

    def place(self, name: str) -> Mapping[str, Any]:
        """Returns a place."""
        return next(way.item for way in self.places if way.item["id"] == name)

    def change(self, place: str) -> Mapping[str, Any]:
        """Returns what the project config changes in a place."""
        found: Mapping[str, Any] = self.changes.get("stages", {}).get(place, {})
        return found

    def stage(self, place: str) -> Owner | None:
        """Returns the stage that stands in a place."""
        return self.config.owners.get(f"{self.workflow.id}.{stage_of(self.place(place))}") if place in self.ids else None

    def part(self, place: str, name: str) -> Mapping[str, Any]:
        """Returns the inputs, reads or writes of the stage in a place."""
        stage = self.stage(place)
        found: Mapping[str, Any] = stage.data.get(name, {}) if stage else {}
        return found

    def parameters(self, place: str) -> dict[str, Any]:
        """Returns what a place passes to its stage."""
        return {**self.place(place).get("with", {}), **self.change(place).get("with", {})}

    def steps(self, place: str) -> list[Way]:
        """Returns the steps of a place in their order."""
        stage = self.stage(place)
        return ways(stage.data["steps"], self.change(place)) if stage else []

    def order(self, place: str) -> list[str]:
        """Returns the ids of the steps of a place."""
        return [way.item["id"] for way in self.steps(place)]

    def way(self, place: str, step: str) -> Way:
        """Returns a step of a place with its transitions."""
        return next(way for way in self.steps(place) if way.item["id"] == step)

    # Проверяющих шага проект называет рядом с with, задание берет их из with.
    def step(self, place: str, name: str) -> dict[str, Any]:
        """Returns a step with the settings of the project."""
        item, settings = self.way(place, name).item, self.change(place).get("steps", {}).get(name, {})
        given = {**item.get("with", {}), **settings.get("with", {})}
        if "reviewers" in settings:
            given["reviewers"] = settings["reviewers"]
        found = {**item, **{key: settings[key] for key in ("enabled", "maxIterations", "timeout", "retry") if key in settings}}
        return found | {"with": given} if given else found

    def outside(self) -> Roots:
        """Returns the roots of workflow.yaml."""
        return {**self._common(), "inputs": lambda: self.run.inputs, "data": lambda: self.run.data,
                "stages": lambda: {name: {"outcome": outcome} for name, outcome in self.run.outcomes.items()}}

    # last - событие или ответ, о котором спрашивает условие шага wait.
    def inside(self, visit: Visit, at: str | None = None, last: Any = None) -> Roots:
        """Returns the roots of the stage of a place when the run comes to a step."""
        reads = self.part(visit.place, "reads")
        order = self.order(visit.place)

        def previous() -> dict[str, Any] | None:
            if last is not None:
                return {"step": at, "outcome": "success", "output": last}
            found = list(visit.results(order, at).values())
            return {"step": found[-1].step, **result(found[-1])} if found else None

        return {**self._common(), "inputs": lambda: self.inputs(visit.place),
                "data": lambda: {name: self.run.data.get(name) for name in reads},
                "steps": lambda: {name: result(run) for name, run in visit.results(order, at).items() if run.status != "skipped"},
                "last": previous}

    # null - значения нет: берется умолчание.
    def inputs(self, place: str) -> dict[str, Any]:
        """Returns the inputs of the stage in a place."""
        declared, given = self.part(place, "inputs"), self.parameters(place)
        found = {}
        for name, spec in declared.items():
            # Запуск одного места получает входы этапа флагами. Умолчание одноименного входа workflow - не флаг.
            value = self.run.inputs[name] if self.run.stage and name in self.run.inputs and self.run.sources.get(name, "config") != "config" else \
                self.render(given.get(name), self.outside())
            if value is None and "default" not in spec:
                raise ExpressionError(msg("input_missing", f"{place}.with.{name}"))
            found[name] = spec["default"] if value is None else value
            wrong = input_problem(declared, name, found[name], f"{place}.with.{name}")
            if wrong:
                raise ExpressionError(wrong)
        return found

    def render(self, value: Any, roots: Roots) -> Any:
        """Returns a value of a workflow file with its expressions computed."""
        return render(value, roots, self._functions())

    def holds(self, condition: str | None, roots: Roots) -> bool:
        """Tells whether a condition is true."""
        return holds(condition, roots, self._functions())

    # None - предела нет.
    def limit(self, value: Any, roots: Roots) -> int | None:
        """Returns the limit of visits to a place or a step."""
        found = self.render(value, roots)
        if found is None:
            return self.engine_limit("maxIterations")
        if found == "max":
            return None
        if isinstance(found, bool) or not str(found).isdigit():
            raise ExpressionError(msg("limit_not_number", found))
        return int(found)

    def engine_limit(self, name: str) -> int:
        """Returns a limit of the section engine.limits."""
        found: int = self.config.values.at(("engine", "limits", name))
        return found

    def uses_input(self, place: str, name: str) -> bool:
        """Tells whether a place takes an input of the workflow."""
        return any(path.root == "inputs" and path.name == name for path in paths([dict(self.place(place)), dict(self.change(place))]))

    def _common(self) -> dict[str, Callable[[], Any]]:
        """Returns the roots both files have."""
        return {"settings": self._settings, "workflow": self._workflow, "run": self._run}

    # Секретов выражение не видит: значение ушло бы в команду или в журнал.
    def _settings(self) -> dict[str, Any]:
        """Returns the config in effect with the base computed."""
        tree = without(self.config.values.tree, set(self.config.secret_paths()))
        return {**tree, "base": git.base_branch(self.config)}

    def _workflow(self) -> dict[str, Any]:
        defaults = {name: setting.get("default") for name, setting in self.workflow.settings.items()}
        return {"name": self.workflow.id, "settings": {**defaults, **self.changes.get("settings", {})}}

    def _run(self) -> dict[str, Any]:
        run = self.run
        return {"id": run.id, "attended": run.attended, "deferred": run.deferred, "requirements": run.requirements, "change": run.change}

    def _functions(self) -> Functions:
        return {"now": self._now, "procedure": self._procedure}

    def _procedure(self, name: str, procedure: str) -> bool:
        """Tells whether the run uses a procedure of an extension."""
        owner = declaring(self.config, name, procedure)
        if owner is None:
            return False
        declared = owner.data["procedures"][procedure]
        return "requires" not in declared or (name, declared["requires"]) in self.run.procedures


def declaring(config: Config, name: str, procedure: str) -> Extension | None:
    """Returns the connected extension that declares a procedure."""
    return next((entry.extension for entry in config.entries
                 if entry.extension.name == name and procedure in entry.extension.data.get("procedures", {})), None)


def result(run: StepRun) -> dict[str, Any]:
    """Returns the result of a step as expressions see it."""
    return {"outcome": run.status, "output": run.output, **({"cause": run.cause} if run.cause else {})}


def without(tree: Mapping[str, Any], hidden: set[tuple[str, ...]], path: tuple[str, ...] = ()) -> dict[str, Any]:
    """Returns a tree without the values at some paths."""
    return {name: without(value, hidden, (*path, name)) if isinstance(value, dict) else value
            for name, value in tree.items() if (*path, name) not in hidden}
