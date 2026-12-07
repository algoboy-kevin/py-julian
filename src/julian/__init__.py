"""julian — per-repository research theses.

The package holds one rule: julian validates conventions, it does not implement
them. It knows about ``RESEARCH.toml``, run manifests, hashes and remotes; it
knows nothing about the research inside a repository.
"""

__version__ = "0.1.0"

#: schema version written by this tool and the only one it reads.
SCHEMA = 1

#: the template a scaffolded repository is stamped with.
TEMPLATE_VERSION = "res-v1"
