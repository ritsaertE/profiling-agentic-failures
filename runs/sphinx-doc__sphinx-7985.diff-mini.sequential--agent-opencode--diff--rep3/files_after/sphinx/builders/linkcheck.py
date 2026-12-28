"""
    sphinx.builders.linkcheck
    ~~~~~~~~~~~~~~~~~~~~~~~~~

    The CheckExternalLinksBuilder class.

    :copyright: Copyright 2007-2020 by the Sphinx team, see AUTHORS.
    :license: BSD, see LICENSE for details.
"""

import json
import posixpath
import queue
import re
import socket
import threading
from html.parser import HTMLParser
from os import path
from typing import Any, Dict, List, Set, Tuple
from urllib.parse import unquote, urlparse

from docutils import nodes
from docutils.nodes import Node
from requests.exceptions import HTTPError

from sphinx.application import Sphinx
from sphinx.builders import Builder
from sphinx.locale import __
from sphinx.util import encode_uri, requests, logging
from sphinx.util.console import (  # type: ignore
    purple, red, darkgreen, darkgray, turquoise
)
from sphinx.util.nodes import get_node_line
from sphinx.util.requests import is_ssl_error


logger = logging.getLogger(__name__)


DEFAULT_REQUEST_HEADERS = {
    'Accept': 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.8',
}


class AnchorCheckParser(HTMLParser):
    """Specialized HTML parser that looks for a specific anchor."""

    def __init__(self, search_anchor: str) -> None:
        super().__init__()

        self.search_anchor = search_anchor
        self.found = False

    def handle_starttag(self, tag: Any, attrs: Any) -> None:
        for key, value in attrs:
            if key in ('id', 'name') and value == self.search_anchor:
                self.found = True
                break


def check_anchor(response: requests.requests.Response, anchor: str) -> bool:
    """Reads HTML data from a response object `response` searching for `anchor`.
    Returns True if anchor was found, False otherwise.
    """
    parser = AnchorCheckParser(anchor)
    # Read file in chunks. If we find a matching anchor, we break
    # the loop early in hopes not to have to download the whole thing.
    for chunk in response.iter_content(chunk_size=4096, decode_unicode=True):
        if isinstance(chunk, bytes):    # requests failed to decode
            chunk = chunk.decode()      # manually try to decode it

        parser.feed(chunk)
        if parser.found:
            break
    parser.close()
    return parser.found


class CheckExternalLinksBuilder(Builder):
    """
    Checks for broken external links.
    """
    name = 'linkcheck'
    epilog = __('Look for any errors in the above output or in '
                '%(outdir)s/output.txt')

    def init(self) -> None:
        self.to_ignore = [re.compile(x) for x in self.app.config.linkcheck_ignore]
        self.anchors_ignore = [re.compile(x)
                               for x in self.app.config.linkcheck_anchors_ignore]
        self.auth = [(re.compile(pattern), auth_info) for pattern, auth_info
                     in self.app.config.linkcheck_auth]
        self.good = set()       # type: Set[str]
        self.broken = {}        # type: Dict[str, str]
        self.redirected = {}    # type: Dict[str, Tuple[str, int]]
        self._anchors = {}      # type: Dict[str, Set[str]]
        self._local_links = {}  # type: Dict[Tuple[str, str], Tuple[str, str, int]]
        # set a timeout for non-responding servers
        socket.setdefaulttimeout(5.0)
        # create output file
        open(path.join(self.outdir, 'output.txt'), 'w').close()
        # create JSON output file
        open(path.join(self.outdir, 'output.json'), 'w').close()

        # create queues and worker threads
        self.wqueue = queue.Queue()  # type: queue.Queue
        self.rqueue = queue.Queue()  # type: queue.Queue
        self.workers = []  # type: List[threading.Thread]
        for i in range(self.app.config.linkcheck_workers):
            thread = threading.Thread(target=self.check_thread)
            thread.setDaemon(True)
            thread.start()
            self.workers.append(thread)

    def check_thread(self) -> None:
        kwargs = {
            'allow_redirects': True,
        }  # type: Dict
        if self.app.config.linkcheck_timeout:
            kwargs['timeout'] = self.app.config.linkcheck_timeout

        def get_request_headers() -> Dict:
            url = urlparse(uri)
            candidates = ["%s://%s" % (url.scheme, url.netloc),
                          "%s://%s/" % (url.scheme, url.netloc),
                          uri,
                          "*"]

            for u in candidates:
                if u in self.config.linkcheck_request_headers:
                    headers = dict(DEFAULT_REQUEST_HEADERS)
                    headers.update(self.config.linkcheck_request_headers[u])
                    return headers

            return {}

        def check_uri() -> Tuple[str, str, int]:
            # split off anchor
            if '#' in uri:
                req_url, anchor = uri.split('#', 1)
                for rex in self.anchors_ignore:
                    if rex.match(anchor):
                        anchor = None
                        break
            else:
                req_url = uri
                anchor = None

            # handle non-ASCII URIs
            try:
                req_url.encode('ascii')
            except UnicodeError:
                req_url = encode_uri(req_url)

            # Get auth info, if any
            for pattern, auth_info in self.auth:
                if pattern.match(uri):
                    break
            else:
                auth_info = None

            # update request headers for the URL
            kwargs['headers'] = get_request_headers()

            try:
                if anchor and self.app.config.linkcheck_anchors:
                    # Read the whole document and see if #anchor exists
                    response = requests.get(req_url, stream=True, config=self.app.config,
                                            auth=auth_info, **kwargs)
                    found = check_anchor(response, unquote(anchor))

                    if not found:
                        raise Exception(__("Anchor '%s' not found") % anchor)
                else:
                    try:
                        # try a HEAD request first, which should be easier on
                        # the server and the network
                        response = requests.head(req_url, config=self.app.config,
                                                 auth=auth_info, **kwargs)
                        response.raise_for_status()
                    except HTTPError:
                        # retry with GET request if that fails, some servers
                        # don't like HEAD requests.
                        response = requests.get(req_url, stream=True, config=self.app.config,
                                                auth=auth_info, **kwargs)
                        response.raise_for_status()
            except HTTPError as err:
                if err.response.status_code == 401:
                    # We'll take "Unauthorized" as working.
                    return 'working', ' - unauthorized', 0
                elif err.response.status_code == 503:
                    # We'll take "Service Unavailable" as ignored.
                    return 'ignored', str(err), 0
                else:
                    return 'broken', str(err), 0
            except Exception as err:
                if is_ssl_error(err):
                    return 'ignored', str(err), 0
                else:
                    return 'broken', str(err), 0
            if response.url.rstrip('/') == req_url.rstrip('/'):
                return 'working', '', 0
            else:
                new_url = response.url
                if anchor:
                    new_url += '#' + anchor
                # history contains any redirects, get last
                if response.history:
                    code = response.history[-1].status_code
                    return 'redirected', new_url, code
                else:
                    return 'redirected', new_url, 0

        def check() -> Tuple[str, str, int]:
            # check for various conditions without bothering the network
            if len(uri) == 0 or uri.startswith(('#', 'mailto:', 'ftp:')):
                return 'unchecked', '', 0
            elif not uri.startswith(('http:', 'https:')):
                return 'local', '', 0
            elif uri in self.good:
                return 'working', 'old', 0
            elif uri in self.broken:
                return 'broken', self.broken[uri], 0
            elif uri in self.redirected:
                return 'redirected', self.redirected[uri][0], self.redirected[uri][1]
            for rex in self.to_ignore:
                if rex.match(uri):
                    return 'ignored', '', 0

            # need to actually check the URI
            for _ in range(self.app.config.linkcheck_retries):
                status, info, code = check_uri()
                if status != "broken":
                    break

            if status == "working":
                self.good.add(uri)
            elif status == "broken":
                self.broken[uri] = info
            elif status == "redirected":
                self.redirected[uri] = (info, code)

            return (status, info, code)

        while True:
            uri, docname, lineno = self.wqueue.get()
            if uri is None:
                break
            status, info, code = check()
            self.rqueue.put((uri, docname, lineno, status, info, code))

    def _is_docname(self, docname: str) -> bool:
        if (not docname or docname.startswith('/') or docname == '..' or
                docname.startswith('../')):
            return False
        if '..' in docname.split('/'):
            return False
        if docname in self.env.found_docs or docname in self.env.all_docs:
            return True

        # Fall back to checking whether a source file exists for this docname.
        try:
            filename = self.env.doc2path(docname, base=True)
            if path.isfile(filename):
                return True
        except Exception:
            pass

        # Also accept a plain .rst source file even if it was not discovered.
        try:
            parts = docname.split('/')
            filename = path.join(self.srcdir, *(parts[:-1] + [parts[-1] + '.rst']))
            return path.isfile(filename)
        except Exception:
            return False

    def _is_generated_path(self, pathname: str) -> bool:
        if not pathname:
            return False
        lower = pathname.lower()
        if lower.endswith('.html'):
            pathname = pathname[:-5]
        elif lower.endswith('.htm'):
            pathname = pathname[:-4]
        top_level = pathname.split('/')[0] if pathname else ''
        if top_level in ('_downloads', '_images', '_static', '_sources'):
            return True
        return pathname in ('genindex', 'py-modindex', 'modindex', 'search')

    def _get_anchor_ids(self, docname: str,
                        doctree: Node = None) -> Tuple[Set[str], bool]:
        if doctree is None and docname in self._anchors:
            return self._anchors[docname], True

        anchors = set(self._anchors.get(docname, set()))
        loaded = False

        if doctree is None:
            try:
                doctree = self.env.get_doctree(docname)
            except Exception:
                doctree = None

        if doctree is not None:
            try:
                for node in doctree.traverse(nodes.Element):
                    ids = getattr(node, 'attributes', {}).get('ids')
                    if ids:
                        anchors.update(ids)
                loaded = True
            except Exception:
                loaded = False

        # Include labels registered in the standard domain for this document.
        try:
            std_domain = self.env.domains.get('std')
        except Exception:
            std_domain = None
        if std_domain is not None:
            label_sets = []  # type: List[Dict]
            try:
                labels = getattr(std_domain, 'labels', None)
                if labels is None:
                    labels = getattr(std_domain, 'data', {}).get('labels', {})
                if labels:
                    label_sets.append(labels)
            except Exception:
                pass
            try:
                anonlabels = getattr(std_domain, 'anonlabels', None)
                if anonlabels is None:
                    anonlabels = getattr(std_domain, 'data', {}).get('anonlabels', {})
                if anonlabels:
                    label_sets.append(anonlabels)
            except Exception:
                pass
            for labels in label_sets:
                try:
                    items = labels.items()
                except Exception:
                    continue
                for label, value in items:
                    try:
                        label_docname, labelid = value[0], value[1]
                    except Exception:
                        continue
                    if label_docname == docname:
                        anchors.add(labelid)

        if loaded:
            self._anchors[docname] = anchors
        return anchors, loaded

    def _is_valid_anchor(self, docname: str, doctree: Node,
                         raw_fragment: str, fragment: str) -> bool:
        if not self.app.config.linkcheck_anchors:
            return True
        for rex in self.anchors_ignore:
            if rex.match(raw_fragment):
                return True

        anchors, loaded = self._get_anchor_ids(docname, doctree)
        if not loaded:
            # Do not turn an unreadable target doctree into a false failure.
            return True
        return fragment in anchors

    def _check_local_link(self, uri: str, docname: str,
                          doctree: Node) -> Tuple[str, str, int]:
        cache_key = (docname, uri)
        if cache_key in self._local_links:
            return self._local_links[cache_key]

        try:
            parsed = urlparse(uri)
        except ValueError:
            result = ('local', '', 0)
            self._local_links[cache_key] = result
            return result

        raw_path = unquote(parsed.path)
        raw_fragment = parsed.fragment
        fragment = unquote(raw_fragment)

        # A fragment-only URI refers to the current document.
        if not raw_path:
            if not fragment:
                if uri.startswith('#'):
                    result = ('unchecked', '', 0)
                else:
                    result = ('local', '', 0)
                self._local_links[cache_key] = result
                return result

            if not self._is_valid_anchor(docname, doctree,
                                         raw_fragment, fragment):
                result = ('broken', __("Anchor '%s' not found") % fragment, 0)
                self._local_links[cache_key] = result
                return result

            result = ('local', '', 0)
            self._local_links[cache_key] = result
            return result

        trailing_slash = raw_path.endswith('/')

        # Normalize the path relative to the current document directory, or the
        # source root if it starts with a leading slash.
        if raw_path.startswith('/'):
            stripped = raw_path.lstrip('/')
            rel_path = posixpath.normpath(stripped) if stripped else ''
        else:
            docdir = posixpath.dirname(docname)
            joined = posixpath.join(docdir, raw_path) if docdir else raw_path
            rel_path = posixpath.normpath(joined)

        if rel_path == '.':
            rel_path = ''

        root_raw = raw_path.lstrip('/')
        root_rel = posixpath.normpath(root_raw) if root_raw else ''
        if root_rel == '.':
            root_rel = ''

        # Sphinx-generated output files/directories are not present in the
        # source tree; do not report them as broken.
        if (self._is_generated_path(rel_path) or
                self._is_generated_path(root_rel)):
            result = ('local', '', 0)
            self._local_links[cache_key] = result
            return result

        # Build candidate docnames for generated document targets.
        target = rel_path
        lower_target = target.lower()
        if lower_target.endswith('.html'):
            target = target[:-5]
        elif lower_target.endswith('.htm'):
            target = target[:-4]

        candidates = []  # type: List[str]
        if target:
            candidates.append(target)
        if trailing_slash:
            if target:
                candidates.append(posixpath.join(target, 'index'))
            else:
                candidates.append('index')
                if self.config.master_doc not in candidates:
                    candidates.append(self.config.master_doc)

        target_docname = None
        for candidate in candidates:
            if self._is_docname(candidate):
                target_docname = candidate
                break

        if target_docname is not None:
            if fragment:
                target_doctree = doctree if target_docname == docname else None
                if not self._is_valid_anchor(target_docname, target_doctree,
                                             raw_fragment, fragment):
                    result = ('broken', __("Anchor '%s' not found") % fragment, 0)
                    self._local_links[cache_key] = result
                    return result
            result = ('local', '', 0)
            self._local_links[cache_key] = result
            return result

        # Check for a physical source/static/download target relative to the
        # document directory or the source root.
        physical_paths = []  # type: List[str]
        if rel_path and rel_path != '..' and not rel_path.startswith('../'):
            physical_paths.append(rel_path)
        if (root_rel and root_rel != '..' and
                not root_rel.startswith('../') and
                root_rel not in physical_paths):
            physical_paths.append(root_rel)

        srcdir = path.abspath(self.srcdir)
        srcdir_prefix = srcdir if srcdir.endswith(path.sep) else srcdir + path.sep
        for physical_path in physical_paths:
            try:
                abs_path = path.abspath(path.join(srcdir, physical_path))
                if abs_path != srcdir and not abs_path.startswith(srcdir_prefix):
                    continue
                if path.exists(abs_path):
                    result = ('local', '', 0)
                    self._local_links[cache_key] = result
                    return result
            except (OSError, ValueError):
                continue

        result = ('broken', __('local link not found: %s') % uri, 0)
        self._local_links[cache_key] = result
        return result

    def process_result(self, result: Tuple[str, str, int, str, str, int]) -> None:
        uri, docname, lineno, status, info, code = result

        filename = self.env.doc2path(docname, None)
        linkstat = dict(filename=filename, lineno=lineno,
                        status=status, code=code, uri=uri,
                        info=info)
        if status == 'unchecked':
            self.write_linkstat(linkstat)
            return
        if status == 'working' and info == 'old':
            self.write_linkstat(linkstat)
            return
        if lineno:
            logger.info('(line %4d) ', lineno, nonl=True)
        if status == 'ignored':
            if info:
                logger.info(darkgray('-ignored- ') + uri + ': ' + info)
            else:
                logger.info(darkgray('-ignored- ') + uri)
            self.write_linkstat(linkstat)
        elif status == 'local':
            logger.info(darkgray('-local-   ') + uri)
            self.write_entry('local', docname, filename, lineno, uri)
            self.write_linkstat(linkstat)
        elif status == 'working':
            logger.info(darkgreen('ok        ') + uri + info)
            self.write_linkstat(linkstat)
        elif status == 'broken':
            if self.app.quiet or self.app.warningiserror:
                logger.warning(__('broken link: %s (%s)'), uri, info,
                               location=(filename, lineno))
            else:
                logger.info(red('broken    ') + uri + red(' - ' + info))
            self.write_entry('broken', docname, filename, lineno, uri + ': ' + info)
            self.write_linkstat(linkstat)
        elif status == 'redirected':
            try:
                text, color = {
                    301: ('permanently', purple),
                    302: ('with Found', purple),
                    303: ('with See Other', purple),
                    307: ('temporarily', turquoise),
                    308: ('permanently', purple),
                }[code]
            except KeyError:
                text, color = ('with unknown code', purple)
            linkstat['text'] = text
            logger.info(color('redirect  ') + uri + color(' - ' + text + ' to ' + info))
            self.write_entry('redirected ' + text, docname, filename,
                             lineno, uri + ' to ' + info)
            self.write_linkstat(linkstat)

    def get_target_uri(self, docname: str, typ: str = None) -> str:
        return docname

    def get_outdated_docs(self) -> Set[str]:
        return self.env.found_docs

    def prepare_writing(self, docnames: Set[str]) -> None:
        return

    def write_doc(self, docname: str, doctree: Node) -> None:
        logger.info('')
        n = 0

        # reference nodes
        for refnode in doctree.traverse(nodes.reference):
            if 'refuri' not in refnode:
                continue
            uri = refnode['refuri']
            if not isinstance(uri, str):
                uri = '' if uri is None else str(uri)
            lineno = get_node_line(refnode)

            if not uri or uri.startswith(('mailto:', 'ftp:', 'http:', 'https:')):
                # Keep non-local and explicitly non-checked URIs on the
                # existing worker path unchanged.
                self.wqueue.put((uri, docname, lineno), False)
                n += 1
                continue

            status = info = code = None
            for rex in self.to_ignore:
                if rex.match(uri):
                    status, info, code = 'ignored', '', 0
                    break

            if status is None:
                try:
                    parsed = urlparse(uri)
                except ValueError:
                    status, info, code = 'local', '', 0
                else:
                    if parsed.scheme or parsed.netloc:
                        # Unsupported schemes and network-path references retain
                        # the existing informational 'local' status.
                        status, info, code = 'local', '', 0
                    else:
                        status, info, code = \
                            self._check_local_link(uri, docname, doctree)

            if status == 'broken':
                self.broken[uri] = info
            self.process_result((uri, docname, lineno, status, info, code))

        # image nodes
        for imgnode in doctree.traverse(nodes.image):
            uri = imgnode['candidates'].get('?')
            if uri and '://' in uri:
                lineno = get_node_line(imgnode)
                self.wqueue.put((uri, docname, lineno), False)
                n += 1

        done = 0
        while done < n:
            self.process_result(self.rqueue.get())
            done += 1

        if self.broken:
            self.app.statuscode = 1

    def write_entry(self, what: str, docname: str, filename: str, line: int,
                    uri: str) -> None:
        with open(path.join(self.outdir, 'output.txt'), 'a') as output:
            output.write("%s:%s: [%s] %s\n" % (filename, line, what, uri))

    def write_linkstat(self, data: dict) -> None:
        with open(path.join(self.outdir, 'output.json'), 'a') as output:
            output.write(json.dumps(data))
            output.write('\n')

    def finish(self) -> None:
        for worker in self.workers:
            self.wqueue.put((None, None, None), False)


def setup(app: Sphinx) -> Dict[str, Any]:
    app.add_builder(CheckExternalLinksBuilder)

    app.add_config_value('linkcheck_ignore', [], None)
    app.add_config_value('linkcheck_auth', [], None)
    app.add_config_value('linkcheck_request_headers', {}, None)
    app.add_config_value('linkcheck_retries', 1, None)
    app.add_config_value('linkcheck_timeout', None, None, [int])
    app.add_config_value('linkcheck_workers', 5, None)
    app.add_config_value('linkcheck_anchors', True, None)
    # Anchors starting with ! are ignored since they are
    # commonly used for dynamic pages
    app.add_config_value('linkcheck_anchors_ignore', ["^!"], None)

    return {
        'version': 'builtin',
        'parallel_read_safe': True,
        'parallel_write_safe': True,
    }
