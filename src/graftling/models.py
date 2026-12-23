"""Candidate models of one Runtime connection, from configuration or its native client.

Discovery reads metadata only: it never starts a model turn, never passes
project resources to the native client and never claims that the account may
call a listed model. Credentials never appear in a result; a failed native
query reports only ``status: unknown`` with a fixed instruction.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Iterable, Mapping

from graftling.child_env import child_environment, is_credential_name
from graftling.links import require_symbolic_links


RUNTIMES = ('claude', 'codex', 'pi', 'dsh', 'antigravity')

# The provider a configured model belongs to when neither the entry nor the
# connection names one; Pi and DSH catalogs always name their own provider.
DEFAULT_PROVIDERS = {'claude': 'anthropic', 'codex': 'openai', 'antigravity': 'antigravity'}

AVAILABLE  = 'Native catalog metadata does not establish account calling permission.'
CONFIGURED = 'Configured models; the Runtime was not queried and account calling permission is not established.'
UNKNOWN    = 'Native metadata query failed. Check installation/login in the original Runtime client and refresh.'

TIMEOUT = 30


def discover_models(connection: Mapping[str, Any]) -> dict:
    """Return the candidate models of one ``config.yml`` Runtime connection.

    Parameters
    ----------
    connection : Mapping
        ``runtime`` (``claude``, ``codex``, ``pi`` or ``dsh``) and optional
        ``home`` (the native home directory), ``provider``, ``base_url``,
        ``api_key_env`` and ``models``. A ``models`` list (strings or
        mappings with ``id`` and optional ``alias``, ``provider`` and
        ``supported_efforts``) is the candidate list itself, and the Runtime
        is not queried. Otherwise the query uses the connection as a child
        would (609):

        - ``provider`` filters the Pi and DSH catalogs, which span providers,
          and names the models of a Claude or Codex connection, whose catalog
          has one provider (default ``anthropic``, and for Codex the home's
          effective ``model_provider``).
        - ``api_key_env`` (a variable name; its value is never returned)
          authenticates a Claude query as ``ANTHROPIC_API_KEY``, a Pi query
          for ``provider`` through a private ``auth.json`` naming ``$NAME``,
          and a DSH query. Codex lists its home's catalog without it.
        - ``base_url`` routes a Claude and a DSH query. Pi takes none (its
          driver refuses such a connection) and Codex lists without it.

    Returns
    -------
    dict
        ``{"runtime", "status", "models", "groups", "message"}``. ``status``
        is ``available`` or ``unknown``; each model is ``{"id", "alias",
        "provider", "supported_efforts"}`` where ``supported_efforts`` is a
        list or ``None`` when the Runtime does not enumerate efforts.
        ``groups`` holds the same models by provider, ``[{"provider",
        "models"}]`` in first-seen order. A DSH result also carries
        ``provider_status`` (provider id to ``available`` or ``unknown``).

    Raises
    ------
    ValueError
        The connection names no supported Runtime or its ``models`` list is
        malformed, or a DSH connection's provider other than
        ``deepseek-official`` names no ``api_key_env`` or is not served by the
        installed DSH, or a Claude connection has ``base_url`` without
        ``api_key_env`` (613); these are configuration errors, not discovery
        failures.

    Examples
    --------
    >>> discover_models({'runtime': 'codex', 'models': ['gpt-5']})['models']
    [{'id': 'gpt-5', 'alias': 'gpt-5', 'provider': 'openai', 'supported_efforts': None}]
    """
    runtime = connection.get('runtime')
    if runtime not in RUNTIMES:
        raise ValueError('Choose claude, codex, pi, dsh or antigravity.')

    if runtime == 'claude' and connection.get('base_url') and not connection.get('api_key_env'):
        from graftling.claude.settings import GATEWAY_KEY_REQUIRED

        # 613: refused as its child is, declared models or not.
        raise ValueError(GATEWAY_KEY_REQUIRED)

    if connection.get('models') is not None:
        models = _configured(connection)
        return {'runtime': runtime, 'status': 'available',
                'models': models, 'groups': _grouped(models), 'message': CONFIGURED}

    query = {'claude': _claude, 'codex': _codex, 'pi': _pi_catalog, 'dsh': _dsh, 'antigravity': _antigravity}[runtime]
    if runtime == 'dsh':
        # A provider DSH cannot serve on the connection's own key is a configuration error.
        _dsh_route(connection)
    try:
        # No project resources, extensions or task prompt enter a discovery query.
        with tempfile.TemporaryDirectory(prefix='agents-models-') as directory:
            found = query(connection, Path(directory))
    except Exception:
        # Native diagnostics may contain endpoint credentials; disclose none.
        return {'runtime': runtime, 'status': 'unknown', 'models': [], 'groups': [], 'message': UNKNOWN}

    # A successful query keeps the metadata message even when DSH marks every
    # provider unknown; the status carries that outcome.
    return {'runtime': runtime, 'status': 'available', **found,
            'groups': _grouped(found['models']), 'message': AVAILABLE}


def _grouped(models: list[dict]) -> list[dict]:
    """Return ``models`` by provider: ``[{"provider", "models"}]``, providers in first-seen order."""
    groups: dict[Any, list[dict]] = {}
    for model in models:
        groups.setdefault(model['provider'], []).append(model)
    return [{'provider': provider, 'models': members} for provider, members in groups.items()]


def _configured(connection: Mapping[str, Any]) -> list[dict]:
    """Normalize a configured candidate list without consulting the Runtime."""
    default = connection.get('provider') or DEFAULT_PROVIDERS.get(connection['runtime'])
    models  = connection['models']
    if not isinstance(models, list):
        raise ValueError('Configured models must be a list.')

    candidates = []
    for entry in models:
        item = {'id': entry} if isinstance(entry, str) else entry
        if (not isinstance(item, Mapping) or not isinstance(item.get('id'), str) or not item['id']
                or set(item) - {'id', 'alias', 'provider', 'supported_efforts'}):
            raise ValueError('A configured model needs an id and only alias, provider or supported_efforts.')
        efforts = item.get('supported_efforts')
        candidates.append({
            'id': item['id'], 'alias': item.get('alias') or item['id'],
            'provider': item.get('provider') or default,
            'supported_efforts': list(efforts) if efforts is not None else None,
        })
    return candidates


def _environment(connection: Mapping[str, Any], variable: str) -> dict[str, str]:
    """Inherit the caller's environment, pointing the native client at the connection's home."""
    environment = dict(os.environ)
    if connection.get('home'):
        environment[variable] = str(connection['home'])
    return environment


def _executable(name: str) -> str:
    """Resolve an installed Runtime client on PATH, or fail without naming anything else."""
    found = shutil.which(name)
    if found is None and name == 'claude':
        from graftling.claude.settings import native_claude

        # Claude Code's documented native installation path.
        native = native_claude()
        found  = str(native) if native.is_file() and os.access(native, os.X_OK) else None
    if found is None:
        raise ValueError('The Runtime client is not installed.')
    return found


def _filter(connection: Mapping[str, Any], models: list[dict]) -> list[dict]:
    """Keep the connection's provider from a catalog that spans providers."""
    provider = connection.get('provider')
    return [model for model in models if provider is None or model['provider'] == provider]


def _run_async(work: Callable[[], Any]) -> Any:
    """Run a coroutine factory to completion, also when the caller already runs a loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(work())
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(work())).result()


def _codex(connection: Mapping[str, Any], cwd: Path) -> dict:
    """Read the effective provider and every ``model/list`` page from the selected home.

    A connection's ``provider`` names the models, as it becomes a child's
    ``model_provider``; otherwise the home's effective one does.
    """
    from graftling.codex.app_server import CodexAppServer

    environment = {'CODEX_HOME': str(connection['home'])} if connection.get('home') else {}
    command     = (_executable('codex'), 'app-server', '--listen', 'stdio://')

    async def query() -> tuple[dict, list[dict]]:
        """Open one stdio service, read configuration and the catalog, then close it."""
        async with CodexAppServer(cwd=cwd, command=command, environment=environment,
                                  request_timeout=TIMEOUT) as server:
            return await server.read_configuration(cwd), await server.list_models()

    configuration, models = _run_async(query)
    provider = connection.get('provider') or configuration.get('model_provider') or 'openai'
    return {'models': [{
        'id': item['model'], 'alias': item.get('displayName') or item['model'],
        'provider': provider,
        'supported_efforts': [effort['reasoningEffort']
                              for effort in item.get('supportedReasoningEfforts', [])],
    } for item in models]}


def _pi_models(connection: Mapping[str, Any], cwd: Path) -> list[dict]:
    """Return Pi's native ``get_available_models`` records of the connection's home.

    The home is the connection's, else ``PI_CODING_AGENT_DIR``, else Pi's own
    default. Pi lists the models its own login and environment authenticate. A
    connection with ``provider`` and ``api_key_env`` is listed as a child of it
    starts: a private ``auth.json`` names that variable for the provider, so
    discovery never handles a credential value.
    """
    chosen = connection.get('home') or os.environ.get('PI_CODING_AGENT_DIR')
    home   = Path(chosen).expanduser() if chosen else Path.home() / '.pi/agent'
    keyed  = connection.get('provider') and connection.get('api_key_env')
    return _pi_available_models(_executable('pi'), home, cwd,
                                provider=connection.get('provider') if keyed else None,
                                api_key_env=connection.get('api_key_env') if keyed else None)


def write_key_reference(agent: Path, provider: str, api_key_env: str) -> None:
    """Write Pi's private ``auth.json`` in ``agent``, naming the key's variable.

    Pi resolves ``$NAME`` from its environment when it needs the key and prefers
    stored auth to the keys of its model files, so the value is never on a
    command line or in a file. Exclusive creation refuses a remaining entry,
    so a link is never written through.
    """
    write_private(agent / 'auth.json', json.dumps({provider: {'type': 'api_key', 'key': '$' + api_key_env}}))


def write_private(path: Path, text: str) -> None:
    """Create ``path`` as a new regular file readable only by this user and write ``text``.

    Exclusive creation refuses a remaining entry, so a link is never written through.
    """
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        stream.write(text)


def stored_login(auth: Path, provider: str) -> dict | None:
    """Return ``{provider: entry}`` from Pi's stored login file ``auth``, or ``None``.

    ``None`` when the file is missing or unreadable, is not a JSON object, or
    holds no entry for ``provider``. The other providers' entries are never
    returned.
    """
    try:
        document = json.loads(Path(auth).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        return None
    if isinstance(document, dict) and provider in document:
        return {provider: document[provider]}
    return None


def _private_catalog(home: Path, agent: Path) -> None:
    """Give ``agent`` what Pi's catalog reads from ``home``, besides the native login.

    ``models.json`` may hold a key, so it stays a link. Pi rewrites
    ``models-store.json`` in place when it refreshes, so a copy keeps ``home``
    unwritten. ``settings.json`` feeds no catalog, and its packages would be
    installed afresh into this empty directory.
    """
    if (home / 'models.json').exists():
        (agent / 'models.json').symlink_to((home / 'models.json').resolve())
    if (home / 'models-store.json').exists():
        shutil.copy(home / 'models-store.json', agent)


def _pi_available_models(executable: str, home: Path, cwd: Path, *selection: str,
                         provider: str | None = None, api_key_env: str | None = None,
                         without: str | None = None, only: Iterable[str] | None = None) -> list[dict]:
    """Return Pi's available-model records of ``home``, read from a private agent directory in ``cwd``.

    Pi creates its stores in the directory it runs on and installs that
    directory's configured packages outside any sandbox, so it never runs on
    ``home``. ``api_key_env`` becomes the private ``auth.json``; without one Pi
    gets a private copy of the native login, a ``0600`` regular file holding
    only ``provider``'s entry when ``provider`` is given and stored, else the
    whole file. Pi locks it beside the copy, so ``home`` may be read-only, and
    a login Pi refreshes there is not written back. ``without`` names one variable
    removed from Pi's environment for this listing; ``only`` names the sole
    credential-class variables left in it.
    """
    # The private agent directory links the native models (Windows: Developer Mode).
    require_symbolic_links('Pi')
    agent = cwd / 'agent'
    agent.mkdir()
    if api_key_env:
        write_key_reference(agent, provider, api_key_env)
    elif (home / 'auth.json').exists():
        login = stored_login(home / 'auth.json', provider) if provider else None
        write_private(agent / 'auth.json', json.dumps(login) if login is not None
                       else (home / 'auth.json').read_text(encoding='utf-8'))
    _private_catalog(home, agent)
    environment = _environment({'home': agent}, 'PI_CODING_AGENT_DIR')
    if without:
        environment.pop(without, None)
    if only is not None:
        environment = child_environment(environment, declared=only)
    completed = subprocess.run(
        [executable, '--mode', 'rpc', '--no-session', '--no-extensions', '--no-skills',
         '--no-prompt-templates', '--no-themes', '--no-context-files', *selection],
        input=json.dumps({'id': 'models', 'type': 'get_available_models'}) + '\n',
        cwd=cwd, env=environment,
        capture_output=True, text=True, encoding='utf-8', timeout=TIMEOUT, check=True,
    )
    for line in completed.stdout.splitlines():
        reply = json.loads(line)
        if reply.get('id') == 'models' and reply.get('success'):
            return reply['data']['models']
    raise ValueError('Pi did not return model metadata.')


def pi_offers(executable: str, home: str, provider: str, model: str, without: str | None = None) -> bool | None:
    """Return whether Pi can authenticate ``provider``/``model``, or ``None`` if the listing fails.

    Pi lists only the models it can authenticate, so no credential is read here.
    """
    try:
        with tempfile.TemporaryDirectory(prefix='graftling-pi-offers-') as directory:
            models = _pi_available_models(executable, Path(home), Path(directory),
                                          '--provider', provider, '--model', model, without=without)
        return any((item['provider'], item['id']) == (provider, model) for item in models)
    except Exception:
        return None


def pi_named_keys(home: str, provider: str) -> tuple[str, ...]:
    """Return the set variables the home's files name as ``provider``'s key.

    Pi 1.4.0 lists a ``models.json`` provider with a plain ``apiKey`` whatever is set, so
    a listing cannot reveal this. It reads ``$NAME`` and ``${NAME}`` from the environment,
    runs a ``!command``, and sends plain text as written. Plain text equal to a set
    variable's name is still returned: the user wrote that name, and it costs nothing.
    Only names are compared; no variable's value is read and nothing here is reported.
    """
    def read(name: str) -> dict:
        """Return one of the home's JSON documents, or nothing if it is unusable."""
        try:
            document = json.loads((Path(home) / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return document if isinstance(document, dict) else {}

    def entry(document: Mapping) -> dict:
        """Return ``provider``'s mapping within ``document``."""
        value = document.get(provider)
        return value if isinstance(value, dict) else {}

    models = read('models.json').get('providers')
    values = (entry(models if isinstance(models, dict) else {}).get('apiKey'), entry(read('auth.json')).get('key'))
    names  = [name for value in values if isinstance(value, str) and not value.startswith('!')
              for name in (value, *re.findall(r'\$\{?([A-Za-z_][A-Za-z0-9_]*)', value))]
    return tuple(dict.fromkeys(name for name in names if name in os.environ))


def pi_default_keys(executable: str, home: str, provider: str, model: str) -> tuple[str, ...]:
    """Return the credential-class variables Pi needs for a model on a connection naming no key.

    A variable the home's files name for this provider comes first (:func:`pi_named_keys`).
    Otherwise Pi maps providers to variables itself, so it is asked by listing with the
    variables kept to a candidate set: none (its native login is enough, or nothing would
    help), those naming the provider, then all with each removed in turn. Only names are
    handled. When Pi cannot answer nothing is added, so uncertainty never hands over a key.
    """
    named = pi_named_keys(home, provider)
    if named:
        return named

    def offers(names: Iterable[str]) -> bool:
        """Whether Pi authenticates the model with only ``names`` kept."""
        try:
            with tempfile.TemporaryDirectory(prefix='graftling-pi-keys-') as directory:
                models = _pi_available_models(executable, Path(home), Path(directory),
                                              '--provider', provider, '--model', model, only=names)
            return any((item['provider'], item['id']) == (provider, model) for item in models)
        except Exception:
            return False

    candidates = [name for name in sorted(os.environ) if is_credential_name(name)]
    if not candidates or offers(()):
        return ()
    label  = re.sub(r'[^A-Z0-9]', '', provider.upper())
    likely = [name for name in candidates if label and label in name.replace('_', '')]
    if likely and offers(likely):
        candidates = likely
    elif not offers(candidates):
        return ()
    for name in tuple(candidates):
        remaining = [item for item in candidates if item != name]
        if offers(remaining):
            candidates = remaining
    return tuple(candidates)


def pi_destination(executable: str, home: str, provider: str, model: str, api_key_env: str | None = None) -> str:
    """Return the hostname Pi sends ``provider``/``model`` requests to.

    Reads Pi's own ``get_available_models`` record for the selected model from
    ``home``, through a private agent directory. With ``api_key_env`` that
    directory's ``auth.json`` names the variable, as a launch does, so a model
    that only that key authenticates is listed; without one the native login
    decides. Extension-only or unavailable models, and destinations that are
    not plain http(s) hosts, are refused rather than launched under another
    provider's network grants. When Pi does not list the model, or exits
    non-zero on ``--provider`` under ``--no-extensions`` while an unfiltered
    listing succeeds, the error names ``provider/model``, points at the host's
    Pi login and ``api_key_env``, and notes that an extension-provided provider
    needs ``base_url`` and ``api``. A failed listing or a destination that is
    not a plain http(s) host gets the unsupported-destination message. No
    message carries a credential value.
    """
    from urllib.parse import urlsplit
    from graftling.runtime import RuntimeAdapterError, credential_environment

    unsupported = RuntimeAdapterError(
        'ROLE_CONFIG_UNSUPPORTED',
        'Pi did not expose a supported native destination for the selected provider/model.',
    )

    def query(*selection: str) -> list[dict]:
        """Run Pi's ``--no-extensions`` catalog query in a fresh private directory."""
        with tempfile.TemporaryDirectory(prefix='graftling-pi-destination-') as directory:
            return _pi_available_models(executable, Path(home), Path(directory), *selection,
                                        provider=provider, api_key_env=api_key_env)

    try:
        if api_key_env:
            credential_environment(api_key_env)
        try:
            models = query('--provider', provider, '--model', model)
        except subprocess.CalledProcessError:
            # Pi exits non-zero when --provider names an extension-only or unknown
            # provider under --no-extensions; retry without --provider/--model to
            # distinguish that from a broken Pi binary.
            models = query()
        selected = next((item for item in models if isinstance(item, dict)
                         and (item.get('provider'), item.get('id')) == (provider, model)), None)
    except Exception:
        raise unsupported from None
    if selected is None:
        raise RuntimeAdapterError(
            'ROLE_CONFIG_UNSUPPORTED',
            f"Pi lists no available model '{provider}/{model}' in the host environment "
            '(check stored Pi login or the api_key_env environment variable; if a Pi extension '
            'provides this provider, it is not visible under --no-extensions, so declare base_url '
            'and api on the connection, using stored Pi login or api_key_env).',
        )
    try:
        destination = urlsplit(selected['baseUrl'])
        if (destination.scheme not in {'http', 'https'} or not destination.hostname
                or destination.username or destination.password):
            raise ValueError('Unsupported destination')
        return destination.hostname
    except Exception:
        raise unsupported from None


def _pi_catalog(connection: Mapping[str, Any], cwd: Path) -> dict:
    """Project Pi's catalog; a reasoning boolean is not an effort enumeration."""
    return {'models': _filter(connection, [{
        'id': model['id'], 'alias': model.get('name') or model['id'],
        'provider': model['provider'], 'supported_efforts': None,
    } for model in _pi_models(connection, cwd)])}


def _dsh_route(connection: Mapping[str, Any]) -> list[dict]:
    """Return the patch rows that route a DSH query as the connection routes a child.

    Raises ``ValueError`` for a provider other than ``deepseek-official`` that
    names no ``api_key_env`` or that the installed DSH does not serve (608).
    """
    from graftling.dsh.errors import DshError
    from graftling.dsh.settings import DEFAULT_PROVIDER, dsh_package, pi_ai_patch, pi_ai_route

    provider = connection.get('provider') or DEFAULT_PROVIDER
    if provider == DEFAULT_PROVIDER:
        route = {name: connection[field] for name, field in (('baseURL', 'base_url'), ('apiKeyEnv', 'api_key_env'))
                 if connection.get(field)}
        return [{'id': 'llm-deepseek', 'config': route}] if route else []
    executable = shutil.which('dsh')
    try:
        if executable is not None or not connection.get('api_key_env'):
            # Without DSH the query itself reports the Runtime unavailable.
            pi_ai_route(provider, connection.get('api_key_env'),
                        dsh_package(executable or '.'))
    except DshError as error:
        raise ValueError(error.message) from None
    return [pi_ai_patch(provider, connection['api_key_env'], connection.get('base_url'))]


def _antigravity(connection: Mapping[str, Any], cwd: Path) -> dict:
    """Ask ``agy acp`` itself (``initialize`` and ``session/new``, no prompt) for this login's models.

    ``executable`` is the host's configured agy (the driver adds it), else ``agy`` on PATH.

    agy keeps its own login; no credential file is read and no fixed catalog is used.
    """
    from graftling.antigravity.acp import agy_executable, list_models

    executable = agy_executable(connection.get('executable'))
    if executable is None:
        raise ValueError('agy is not installed.')
    found = list_models(executable, timeout=TIMEOUT)
    return {'models': [{'id': model['id'], 'alias': model['name'], 'provider': 'antigravity',
                        'supported_efforts': None} for model in found['models']]}


def _dsh(connection: Mapping[str, Any], cwd: Path) -> dict:
    """Read the host-generation catalog of an owned ``dsh web``; never create a Session.

    As for a child, the endpoint and key are the connection's: the parent's
    endpoint variables are removed, and what the connection declares reaches DSH
    through a patch in ``cwd``, so the connection's home gains nothing. A
    provider other than ``deepseek-official`` gets the child's llm-pi-ai route
    (608), and is refused as a child's would be.
    """
    from graftling.dsh.service import DshService
    from graftling.dsh.settings import AMBIENT_ENDPOINTS

    environment = _environment(connection, 'DSH_HOME')
    for ambient in AMBIENT_ENDPOINTS:
        environment.pop(ambient, None)
    rows    = _dsh_route(connection)
    options = {}
    if rows:
        options['profile_patch'] = cwd / 'discovery.patch.yml'
        options['profile_patch'].write_text(json.dumps(rows), encoding='utf-8')
    service = DshService(_executable('dsh'), cwd, environment, **options)
    try:
        service.start()
        catalog = service.rpc('session/modelCatalog')
    finally:
        service.close()

    models = _filter(connection, [{
        'id': model['id'], 'alias': model.get('name') or model['id'], 'provider': group['id'],
        'supported_efforts': ([effort['id'] for effort in model['reasoning']['efforts']]
                              if model.get('reasoning') is not None else None),
    } for group in catalog['groups'] for model in group['models']])
    providers = {group['id']: 'available' for group in catalog['groups']}
    providers.update({failure['id']: 'unknown' for failure in catalog.get('failures', [])})

    # Every provider failing leaves the catalog unknown rather than empty.
    return {'models': models, 'provider_status': providers,
            'status': 'available' if models or not catalog.get('failures') else 'unknown'}


def _claude(connection: Mapping[str, Any], cwd: Path) -> dict:
    """Read the official ``initialize`` model catalog without sending user input.

    The connection's endpoint and key reach Claude as they reach a child
    (``ANTHROPIC_BASE_URL``, ``ANTHROPIC_API_KEY`` from ``api_key_env``), and
    its ``provider`` names the models; Claude has no native provider setting.
    With either one, the query's environment keeps no credential-class
    variable but ``api_key_env`` (:func:`graftling.child_env.child_environment`),
    so no host login reaches that endpoint. Without both it is the caller's
    environment, for the native login.
    """
    from graftling.runtime import credential_environment

    command = [_executable('claude'), '--print', '--verbose', '--input-format', 'stream-json',
               '--output-format', 'stream-json', '--restricted', '--no-session-persistence',
               '--tools', '', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}']
    query   = {'type': 'control_request', 'request_id': 'catalog',
               'request': {'subtype': 'initialize'}}

    from graftling.claude.settings import GATEWAY_EXCLUDED, GATEWAY_SETTING_SOURCES

    environment = _environment(connection, 'CLAUDE_CONFIG_DIR')
    if connection.get('base_url') or connection.get('api_key_env'):
        # Filtered like the connection's child (child_env.py): no host credential,
        # login or other key reaches the connection's endpoint, only its own key.
        environment = child_environment(environment, api_key_env=connection.get('api_key_env'))
    if connection.get('base_url'):
        # As its child (613): no host settings file, extra credential or route.
        command += GATEWAY_SETTING_SOURCES
        for name in GATEWAY_EXCLUDED:
            environment.pop(name, None)
        environment['ANTHROPIC_BASE_URL'] = connection['base_url']
    if connection.get('api_key_env'):
        for name in ('ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN'):
            environment.pop(name, None)
        name = connection['api_key_env']
        environment['ANTHROPIC_API_KEY'] = credential_environment(name)[name]
    provider = connection.get('provider') or DEFAULT_PROVIDERS['claude']

    response = subprocess.run(
        command, input=json.dumps(query) + '\n', text=True, encoding='utf-8', capture_output=True,
        timeout=TIMEOUT, env=environment, cwd=cwd, check=True,
    )
    for line in response.stdout.splitlines():
        event = json.loads(line)
        reply = event.get('response', {})
        if event.get('type') == 'control_response' and reply.get('request_id') == 'catalog':
            if reply.get('subtype') != 'success':
                raise ValueError('Claude initialization failed.')
            # resolved_model: the full id Claude starts for this entry, e.g. haiku -> claude-haiku-5-5 (574).
            return {'models': [{
                'id': item['value'], 'alias': item.get('displayName', item['value']),
                'provider': provider, 'supported_efforts': item.get('supportedEffortLevels'),
                **({'resolved_model': item['resolvedModel']} if isinstance(item.get('resolvedModel'), str)
                   and item['resolvedModel'] else {}),
            } for item in reply['response']['models']]}
    raise ValueError('Claude did not expose a model catalog.')
