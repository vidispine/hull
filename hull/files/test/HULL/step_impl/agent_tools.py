import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

import yaml
from getgauge.python import step, data_store

STEP_IMPL = os.path.dirname(os.path.realpath(__file__))
HULL_PATH = os.path.normpath(os.path.join(STEP_IMPL, '..', '..', '..', '..'))
SCRIPTS = os.path.join(HULL_PATH, 'files', 'scripts')
SOURCES = os.path.join(STEP_IMPL, '..', 'sources')


def mcp_session(calls):
    """Run the HULL MCP server, initialize it and send the calls, return the results."""
    server = subprocess.Popen([sys.executable, os.path.join(SCRIPTS, 'hull_mcp.py')], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    def send(message):
        server.stdin.write(json.dumps(message) + "\n")
        server.stdin.flush()
    def receive():
        line = server.stdout.readline()
        assert line, "The MCP server closed the connection: " + server.stderr.read()
        return json.loads(line)
    try:
        send({"jsonrpc": "2.0", "id": 0, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "gauge", "version": "1"}}})
        initialized = receive()
        assert initialized["result"]["protocolVersion"] == "2025-06-18", initialized
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        results = []
        for index, (method, params) in enumerate(calls, 1):
            send({"jsonrpc": "2.0", "id": index, "method": method, "params": params})
            response = receive()
            assert response["id"] == index and "result" in response, response
            results.append(response["result"])
        return results
    finally:
        server.stdin.close()
        server.wait(timeout=60)


def call_tool(name, arguments):
    result = mcp_session([("tools/call", {"name": name, "arguments": arguments})])[0]
    text = result["content"][0]["text"]
    print(text)
    assert not result["isError"], text
    return text


@step("Validate values file <file> with hull_validate.py")
def validate_values_file_with_hull_validate(file):
    result = subprocess.run([sys.executable, os.path.join(SCRIPTS, 'hull_validate.py'), '--hull', HULL_PATH,
                             '--no-render', '-f', os.path.join(SOURCES, 'agent_tools', file)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    print(result.stdout, result.stderr)
    data_store.scenario['validation'] = result


@step("The validation exit code is <code> and the output contains <text>")
def the_validation_exit_code_is_and_the_output_contains(code, text):
    result = data_store.scenario['validation']
    assert result.returncode == int(code), f"Exit code {result.returncode}:\n{result.stdout}\n{result.stderr}"
    assert text in result.stdout, f"'{text}' not found in:\n{result.stdout}"


@step("The HULL schema validates values below a top-level hull key")
def the_hull_schema_validates_values_below_a_top_level_hull_key():
    from jsonschema import Draft7Validator
    with open(os.path.join(HULL_PATH, 'values.schema.json'), encoding='utf-8') as file:
        validator = Draft7Validator(json.load(file))
    assert not list(validator.iter_errors({'hull': {'objects': {}}, 'global': {}, 'subchart': {'any': 1}}))
    errors = list(validator.iter_errors({'hull': {'objects': {'deploymnet': {}}}}))
    assert errors, "a values file with an unknown object type below 'hull' was accepted"
    errors = list(validator.iter_errors({'objects': {'deploymnet': {}}}))
    assert errors, "the values of the hull key itself with an unknown object type were accepted"


@step("The HULL MCP server lists the tools <names>")
def the_hull_mcp_server_lists_the_tools(names):
    result = mcp_session([("tools/list", {})])[0]
    listed = [tool["name"] for tool in result["tools"]]
    assert listed == names.split(","), listed
    for tool in result["tools"]:
        assert tool["description"] and tool["inputSchema"]["type"] == "object", tool


@step("Look up <query> with the HULL MCP schema tool and the result contains <text>")
def look_up_with_the_hull_mcp_schema_tool_and_the_result_contains(query, text):
    result = call_tool("hull_schema", {"query": query})
    assert text in result, f"'{text}' not found"


@step("Get the HULL documentation <topic> with the MCP server and the result contains <text>")
def get_the_hull_documentation_with_the_mcp_server_and_the_result_contains(topic, text):
    result = call_tool("hull_docs", {"topic": topic})
    assert text in result, f"'{text}' not found"


@step("Import manifests <file> for release <release> in namespace <namespace> into a chart with the MCP server")
def import_manifests_into_a_chart_with_the_mcp_server(file, release, namespace):
    chart_dir = os.path.join(tempfile.mkdtemp(prefix="hull-mcp-test-"), "imported")
    result = call_tool("hull_import", {"manifests_path": os.path.join(SOURCES, 'import', file), "chart_dir": chart_dir,
                                        "release_name": release, "namespace": namespace})
    assert "Verification:" in result and "different" not in result and "missing" not in result, result
    data_store.scenario['mcp_chart'] = chart_dir


@step("Validate the chart imported with the MCP server and the result contains <text>")
def validate_the_chart_imported_with_the_mcp_server_and_the_result_contains(text):
    result = call_tool("hull_validate", {"chart_dir": data_store.scenario['mcp_chart']})
    assert text in result, f"'{text}' not found"


@step("Render the chart imported with the MCP server selecting kind <kind> and the result contains <text>")
def render_the_chart_imported_with_the_mcp_server_selecting_kind_and_the_result_contains(kind, text):
    result = call_tool("hull_render", {"chart_dir": data_store.scenario['mcp_chart'], "kind": kind})
    assert text in result, f"'{text}' not found"


def unpack_with_mcp(archive_path, cache):
    """unpacked() of the MCP server in a separate process, which writes no bytecode next to the scripts."""
    code = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport hull_mcp\n"
            "try:\n    print(hull_mcp.unpacked(sys.argv[2]))\n"
            "except ValueError as error:\n    print(error)\n    sys.exit(3)\n")
    return subprocess.run([sys.executable, "-B", "-c", code, SCRIPTS, archive_path], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, env=dict(os.environ, CLAUDE_PLUGIN_DATA=cache))


def crafted_archive(path, entries):
    """A gzipped tar archive with a regular hull/Chart.yaml followed by the given (name, type, link, data) entries."""
    with tarfile.open(path, "w:gz") as archive:
        for name, kind, link, data in [("hull/Chart.yaml", tarfile.REGTYPE, "", b"name: hull\n")] + entries:
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.size = kind, link, len(data)
            archive.addfile(info, io.BytesIO(data) if data else None)


@step("The HULL MCP server refuses chart archives with links, special files or paths outside its cache")
def the_hull_mcp_server_refuses_chart_archives_that_could_write_outside_its_cache():
    work = tempfile.mkdtemp(prefix="hull-unpack-test-")
    outside, cache = os.path.join(work, "outside"), os.path.join(work, "cache")
    os.makedirs(outside)
    victim = os.path.join(outside, "victim.txt")
    with open(victim, "w", encoding="utf-8") as file:
        file.write("unchanged")
    cases = {
        "symlink": [("hull/link", tarfile.SYMTYPE, outside, b""), ("hull/link/escaped.txt", tarfile.REGTYPE, "", b"x")],
        "relative-symlink": [("hull/link", tarfile.SYMTYPE, "../../outside", b""),
                             ("hull/link/escaped.txt", tarfile.REGTYPE, "", b"x")],
        "hardlink": [("hull/victim", tarfile.LNKTYPE, victim, b""), ("hull/victim", tarfile.REGTYPE, "", b"changed")],
        "absolute-path": [(os.path.join(outside, "absolute.txt"), tarfile.REGTYPE, "", b"x")],
        "parent-path": [("hull/../../outside/parent.txt", tarfile.REGTYPE, "", b"x")],
        "backslash-path": [("hull\\..\\..\\outside\\backslash.txt", tarfile.REGTYPE, "", b"x")],
        "dots-and-spaces-path": [("hull/.. /.. /outside/dots.txt", tarfile.REGTYPE, "", b"x")],
        "windows-device-name": [("hull/con.yaml", tarfile.REGTYPE, "", b"x")],
        "fifo": [("hull/fifo", tarfile.FIFOTYPE, "", b"")],
        "device": [("hull/device", tarfile.CHRTYPE, "", b"")],
    }
    problems = []
    for case, entries in cases.items():
        archive = os.path.join(work, f"hull-{case}.tgz")
        crafted_archive(archive, entries)
        result = unpack_with_mcp(archive, cache)
        if result.returncode != 3 or "refusing to unpack" not in result.stdout:
            problems.append(f"{case}: not refused, exit code {result.returncode}: {result.stdout} {result.stderr}")
    with open(victim, encoding="utf-8") as file:
        if file.read() != "unchanged":
            problems.append("victim.txt was changed")
    if sorted(os.listdir(outside)) != ["victim.txt"]:
        problems.append(f"files written outside the cache: {sorted(os.listdir(outside))}")
    if os.path.isdir(cache) and os.listdir(cache):
        problems.append(f"refused archives left something in the cache: {os.listdir(cache)}")
    shutil.rmtree(work, ignore_errors=True)
    assert not problems, "\n".join(problems)


@step("The HULL MCP server unpacks a packaged HULL chart completely")
def the_hull_mcp_server_unpacks_a_packaged_hull_chart_completely():
    work = tempfile.mkdtemp(prefix="hull-unpack-test-")
    result = subprocess.run([os.environ.get("helm_binary", "helm"), "package", HULL_PATH, "-d", work],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert result.returncode == 0, result.stderr
    package = next(os.path.join(work, name) for name in os.listdir(work) if name.endswith(".tgz"))
    result = unpack_with_mcp(package, os.path.join(work, "cache"))
    assert result.returncode == 0, result.stdout + result.stderr
    unpacked_dir = result.stdout.strip()
    with tarfile.open(package, "r:gz") as archive:
        expected = {m.name.split("/", 1)[1]: archive.extractfile(m).read() for m in archive.getmembers() if m.isfile()}
    found = {}
    for directory, _, files in os.walk(unpacked_dir):
        for name in files:
            with open(os.path.join(directory, name), "rb") as file:
                found[os.path.relpath(os.path.join(directory, name), unpacked_dir).replace(os.sep, "/")] = file.read()
    shutil.rmtree(work, ignore_errors=True)
    assert found == expected, f"unpacked {len(found)} files, the package has {len(expected)}"


def hull_dependency_copy(chart_dir):
    """A chart in chart_dir whose HULL dependency is an unpacked copy of the HULL chart under test."""
    hull = os.path.join(chart_dir, "charts", "hull")
    for name in ("Chart.yaml", "values.yaml", "values.schema.json"):
        os.makedirs(hull, exist_ok=True)
        shutil.copy(os.path.join(HULL_PATH, name), hull)
    for name in ("templates", os.path.join("files", "doc")):
        shutil.copytree(os.path.join(HULL_PATH, name), os.path.join(hull, name))
    with open(os.path.join(chart_dir, "Chart.yaml"), "w", encoding="utf-8") as file:
        file.write("apiVersion: v2\nname: chart\nversion: 0.1.0\n")
    with open(os.path.join(chart_dir, "values.yaml"), "w", encoding="utf-8") as file:
        file.write("hull: {}\n")
    return hull


@step("The HULL importer writes no file through a link in the chart directory")
def the_hull_importer_writes_no_file_through_a_link_in_the_chart_directory():
    work = tempfile.mkdtemp(prefix="hull-import-links-")
    victim = os.path.join(work, "victim.txt")
    with open(victim, "w", encoding="utf-8") as file:
        file.write("unchanged")
    problems = []
    for planted in ("values.yaml", "Chart.yaml", "templates", "charts"):
        chart = os.path.join(work, f"chart-{planted}")
        os.makedirs(chart)
        os.symlink(victim if "." in planted else work, os.path.join(chart, planted))
        result = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "hull_import.py"), "--hull", HULL_PATH,
                                 "--chart", chart, os.path.join(SOURCES, "import", "classic-chart.yaml")],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode == 0 or "refusing to write" not in result.stderr:
            problems.append(f"{planted}: not refused, exit code {result.returncode}: {result.stderr[-300:]}")
    with open(victim, encoding="utf-8") as file:
        if file.read() != "unchanged":
            problems.append("victim.txt was changed")
    if os.path.exists(os.path.join(work, "hull")) or os.path.exists(os.path.join(work, "hull.yaml")):
        problems.append("files were written through the planted directory links")
    shutil.rmtree(work, ignore_errors=True)
    assert not problems, "\n".join(problems)


@step("The HULL MCP server refuses a HULL dependency directory with a link leading out of it")
def the_hull_mcp_server_refuses_a_hull_dependency_directory_with_a_link_leading_out_of_it():
    work = tempfile.mkdtemp(prefix="hull-dependency-links-")
    secret = os.path.join(work, "secret.txt")
    with open(secret, "w", encoding="utf-8") as file:
        file.write("TOP-SECRET")
    chart = os.path.join(work, "chart")
    guide = os.path.join(hull_dependency_copy(chart), "files", "doc", "agents.md")
    os.remove(guide)
    os.symlink(secret, guide)
    result = mcp_session([("tools/call", {"name": "hull_docs", "arguments": {"topic": "guide", "chart_dir": chart}})])[0]
    text = result["content"][0]["text"]
    shutil.rmtree(work, ignore_errors=True)
    assert result["isError"] and "refusing to use" in text and "TOP-SECRET" not in text, text


@step("The HULL schema check follows no references outside the schema")
def the_hull_schema_check_follows_no_references_outside_the_schema():
    work = tempfile.mkdtemp(prefix="hull-schema-refs-")
    chart = os.path.join(work, "chart")
    schema = os.path.join(hull_dependency_copy(chart), "values.schema.json")
    with open(schema, "w", encoding="utf-8") as file:
        json.dump({"$ref": "file://" + os.path.join(work, "elsewhere.json")}, file)
    result = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "hull_validate.py"), "--no-render", chart],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    shutil.rmtree(work, ignore_errors=True)
    output = result.stdout + result.stderr
    assert result.returncode != 0 and "only references within the schema" in output, output


@step("The Claude Code plugin has the version of the HULL chart")
def the_claude_code_plugin_has_the_version_of_the_hull_chart():
    with open(os.path.join(SCRIPTS, '.claude-plugin', 'plugin.json'), encoding='utf-8') as file:
        plugin = json.load(file)
    with open(os.path.join(HULL_PATH, 'Chart.yaml'), encoding='utf-8') as file:
        chart = yaml.safe_load(file)
    assert plugin["version"] == str(chart["version"]), f"plugin.json has {plugin['version']}, Chart.yaml {chart['version']}"
    with open(os.path.join(SCRIPTS, 'skills', 'hull', 'SKILL.md'), encoding='utf-8') as file:
        skill = file.read()
    assert skill.startswith("---\nname: hull\ndescription: "), "SKILL.md frontmatter"
