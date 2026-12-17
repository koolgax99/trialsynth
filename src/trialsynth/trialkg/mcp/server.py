"""MCP server: a hand-picked set of trialkg.db.queries functions as tools.

The REST API serves every query; this server exposes only the few an agent
needs, so a new query does not become a tool by accident.

Run locally over stdio (e.g. for Claude Code)::

    claude mcp add trialkg -- trialkg-mcp

or as a shared service over Streamable HTTP, at /mcp::

    trialkg-mcp --transport http --host 0.0.0.0 --port 8001
"""

import inspect
import logging

import click
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from starlette.requests import Request
from starlette.responses import JSONResponse

from trialsynth.trialkg.db import queries as q
from trialsynth.trialkg.db.client import get_client

__all__ = ["mcp"]

INSTRUCTIONS = """\
trialkg is a read-only graph of clinical trials and their results.

What is in it:
- Registry trials from ClinicalTrials.gov (clinicaltrials:NCT01234567):
  title, status, phase, design, dates, conditions, drugs, sites and
  linked PubMed papers (pubmed:33264544).
- Trial results (TrialResult), extracted automatically from a paper's
  abstract (pubmed:<pmid>#result) or from a registry record
  (clinicaltrials:<nct>#result): arms, metrics, adverse events, eligibility
  criteria, outcomes, statistical comparisons and required genes.
- Genes, drugs and conditions as CURIEs (hgnc:3236, chebi:45783,
  mesh:D001943).

Workflow:
1. Turn names into CURIEs with search_entities. Never guess a CURIE; pass
   ids exactly as one tool's output gives them to another.
2. Find trials:
   - browse_trials filters by condition, drug, gene, country, phase,
     status, study type, randomization, start years and free text. It
     returns one page (skip, limit), the total and counts by phase, status
     and study type.
   - trial_stats answers "how many" and "which most" questions over the
     same filters: trials by start year, top countries, conditions and
     drugs.
   - Country names must match get_site_countries exactly.
   - search_by_meaning finds trials and papers from free text.
   - search_criteria finds an exact phrase in eligibility criteria.
   - get_trials_for_marker finds trials whose registry record requires a
     gene or variant for inclusion.
   - get_adverse_events_for_drug ranks adverse events across all papers of
     trials that test a drug.
3. Look at one trial with get_trial, get_drugs_for_trial,
   get_diseases_for_trial, get_sites_for_trial and
   get_publications_for_trial. Papers with has_result true have extracted
   results; results_paper true means the paper reports this trial's
   results rather than background.
4. Read results with get_full_trial_result, passing
   pubmed:<pmid>#result for a paper or clinicaltrials:<nct>#result for the
   registry record.

Extracted results can contain extraction errors. Cite the trial or paper id
behind every claim so the user can check the source.
"""

mcp = FastMCP("trialkg", instructions=INSTRUCTIONS)


def _add_tool(func):
    """Register a query function as an MCP tool of the same name."""

    def run(**kwargs):
        result = func(**kwargs)
        if result is None:
            raise ToolError(
                f"Not in the graph: {kwargs}. Pass ids exactly as another "
                "tool returned them; search_entities finds gene, drug and "
                "condition CURIEs."
            )
        if result == []:
            return f"No matches for {kwargs}."
        return q.to_json(result)

    # FastMCP builds the tool's input schema from this signature, which
    # hides `client`; the name shows in validation errors.
    run.__name__ = run.__qualname__ = func.__name__
    run.__signature__ = q.public_signature(func)
    run.__annotations__ = {
        p.name: p.annotation for p in run.__signature__.parameters.values()
    }
    mcp.tool(
        run,
        description=inspect.getdoc(func),
        annotations={"readOnlyHint": True},
    )


TOOLS = [
    # Find entities, trials and papers.
    q.search_entities,
    q.search_by_meaning,
    q.search_criteria,
    q.browse_trials,
    q.trial_stats,
    q.get_site_countries,
    q.get_trials_for_marker,
    q.get_adverse_events_for_drug,
    # One trial.
    q.get_trial,
    q.get_drugs_for_trial,
    q.get_diseases_for_trial,
    q.get_sites_for_trial,
    q.get_publications_for_trial,
    # One trial result, whole; covers the per-part queries.
    q.get_full_trial_result,
]

for _func in TOOLS:
    _add_tool(_func)


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    """Report whether Neo4j answers; 503 if it does not."""
    try:
        ok = get_client().ping()
    except Exception:  # Neo4j not reachable yet, so no client.
        ok = False
    return JSONResponse({"neo4j": ok}, status_code=200 if ok else 503)


@click.command()
@click.option(
    "--transport",
    type=click.Choice(["stdio", "http"]),
    default="stdio",
    show_default=True,
)
@click.option(
    "--host",
    default="127.0.0.1",
    show_default=True,
    help="Bind address for http.",
)
@click.option("--port", default=8001, show_default=True, help="Port for http.")
def main(transport, host, port):
    """Run the trialkg MCP server."""
    # stdout carries the protocol under stdio, so log to stderr only.
    logging.basicConfig(level=logging.INFO)
    if transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="http", host=host, port=port)


if __name__ == "__main__":
    main()
