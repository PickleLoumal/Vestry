"""Native command graphs share one domain transaction and one publication."""

import re
from graphlib import TopologicalSorter
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from vestry.query_session import remember_results, writing_scope
from vestry.vql.contracts import CommandInputError, MutationProgram, Write, WriteRequest
from vestry.vql.coordinates import RESULT_POINTER_PATTERN
from vestry.vql.results import CapturedSource, scalar_value, seal_result


def step_reference(reference):
    address = urlsplit(reference)
    if address.scheme == "vql" and address.netloc == "steps":
        if not re.fullmatch(
            RESULT_POINTER_PATTERN, "#" + address.fragment
        ) or not address.fragment.startswith("/rows/"):
            raise ValueError(
                "A mutation dependency addresses a zero-based result row field"
            )
        _, ordinal, field = unquote(address.fragment).split("/")[1:]
        return (
            unquote(address.path.lstrip("/")),
            int(ordinal),
            field.replace("~1", "/").replace("~0", "~"),
        )
    return None


class CommandExecutor:
    def __init__(self, commands, *, transaction_scope):
        self.commands = {(c.domain, c.action): c for c in commands}
        self.transaction_scope = transaction_scope

    def resolve(self, request):
        try:
            return self.commands[request.domain, request.action]
        except KeyError as exc:
            raise CommandInputError(
                f"Unknown VQL command: {request.domain}.{request.action}"
            ) from exc

    def bind(self, request, resolve_reference):
        command = self.resolve(request)
        return (
            request,
            command,
            request.decode_parameters(command.parameters, resolve_reference),
        )

    async def execute(self, arguments, *, resolve_reference=None):
        request = WriteRequest.model_validate(arguments).root
        program = (
            MutationProgram(commands=[request])
            if isinstance(request, Write)
            else request
        )
        return await self.execute_program(program, resolve_reference=resolve_reference)

    @staticmethod
    def capture(output, observations, steps, command, parameters, data):
        source = CapturedSource.capture(
            command, parameters.model_dump(mode="json"), data
        )
        index = len(output["sources"])
        output["sources"].append(source.node)
        # Bind a committed set once. Named steps select rows of that one source,
        # rather than re-extracting or copying its complete data for every step.
        bound = {
            suffix: source.bind(suffix, shape, index, observations)
            for suffix, shape in (("", command), *command.results.items())
        }
        if len(steps) == 1:
            request, _, _ = steps[0]
            for suffix, item in bound.items():
                name = request.name + (f"_{suffix}" if suffix else "")
                output["outputs"].append(name)
                output["items"][name] = item
            return
        identity = command.keys[0]
        related = {}
        for suffix, item in bound.items():
            if not suffix:
                continue
            grouped = related[suffix] = {}
            for row in item["rows"]:
                value = scalar_value(
                    observations[row["cells"][identity]].model_dump(mode="json")
                )
                grouped.setdefault(value, []).append(row)
        offset = 0
        for request, _, operands in steps:
            count = len(getattr(operands, command.batch_field))
            rows = bound[""]["rows"][offset : offset + count]
            offset += count
            ids = dict.fromkeys(
                scalar_value(
                    observations[row["cells"][identity]].model_dump(mode="json")
                )
                for row in rows
            )
            for suffix, item in bound.items():
                name = request.name + (f"_{suffix}" if suffix else "")
                selected = (
                    [row for key in ids for row in related[suffix].get(key, ())]
                    if suffix
                    else rows
                )
                output["outputs"].append(name)
                output["items"][name] = {
                    **item,
                    "result_id": uuid4().hex,
                    "rows": selected,
                }

    async def execute_program(self, program, *, resolve_reference=None):
        steps = {step.name: step for step in program.commands}
        owners = {}
        for step in program.commands:
            command = self.resolve(step)
            owners[step.name] = step.name
            owners.update(
                (f"{step.name}_{name}", step.name) for name in command.results
            )
        if len(owners) != sum(
            1 + len(self.commands[s.domain, s.action].results) for s in program.commands
        ):
            raise ValueError("Mutation command and related result names must be unique")
        if program.outputs is not None and set(program.outputs) - owners.keys():
            raise ValueError("Mutation outputs must address named command results")
        references = {
            ref: step_reference(ref)
            for step in program.commands
            for ref in step.bindings.values()
        }
        dependencies = {}
        for step in program.commands:
            local = [
                address
                for ref in step.bindings.values()
                if (address := references[ref])
            ]
            dependencies[step.name] = tuple(
                dict.fromkeys(owners[name] for name, _, _ in local)
            )
        order = tuple(TopologicalSorter(dependencies).static_order())
        prepared = {}
        validated = {}
        for name in order:
            if dependencies[name]:
                continue
            if name not in validated:
                validated[name] = self.bind(steps[name], resolve_reference)
            _, command, parameters = validated[name]
            prepared[name] = (
                await command.prepare(parameters) if command.prepare else parameters
            )
        output = {
            "protocol": "vql/1",
            "sources": [],
            "items": {},
            "observations": [],
            "outputs": [],
            "committed": True,
            "plan": program.model_dump(
                mode="json", exclude={"commands": {"__all__": {"parameters"}}}
            ),
        }
        observations = {}

        def resolve(reference):
            address = references[reference]
            if address is None:
                return resolve_reference(reference)
            name, ordinal, field = address
            locator = output["items"][name]["rows"][ordinal]["cells"][field]
            return scalar_value(observations[locator].model_dump(mode="json"))

        with writing_scope():
            async with self.transaction_scope():
                completed = set()
                pending = iter(order)
                name = next(pending, None)
                while name is not None:
                    if name not in validated:
                        validated[name] = self.bind(steps[name], resolve)
                    _, command, parameters = validated[name]
                    if name not in prepared:
                        prepared[name] = (
                            await command.prepare(parameters)
                            if command.prepare
                            else parameters
                        )
                    group = [validated[name]]
                    next_name = next(pending, None)
                    if command.batch_field is not None:
                        common = parameters.model_dump(exclude={command.batch_field})
                        while (
                            next_name is not None
                            and set(dependencies[next_name]) <= completed
                        ):
                            candidate = steps[next_name]
                            if (candidate.domain, candidate.action) != (
                                command.domain,
                                command.action,
                            ):
                                break
                            if next_name not in validated:
                                validated[next_name] = self.bind(candidate, resolve)
                            _, _, values = validated[next_name]
                            if (
                                values.model_dump(exclude={command.batch_field})
                                != common
                            ):
                                break
                            group.append(validated[next_name])
                            next_name = next(pending, None)
                    values = (
                        parameters.model_copy(
                            update={
                                command.batch_field: [
                                    row
                                    for _, _, operands in group
                                    for row in getattr(operands, command.batch_field)
                                ]
                            }
                        )
                        if len(group) > 1
                        else parameters
                    )
                    execution_values = values if len(group) > 1 else prepared[name]
                    async with command.execute(execution_values) as data:
                        self.capture(output, observations, group, command, values, data)
                    completed.update(request.name for request, _, _ in group)
                    name = next_name
                if program.outputs is not None:
                    output["outputs"] = program.outputs
                result = seal_result(output, observations)
        return remember_results(result)
