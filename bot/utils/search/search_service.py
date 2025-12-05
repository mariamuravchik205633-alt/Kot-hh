"""Search execution helpers (HH API wrapper)."""

import asyncio
import time

from bot.services.hh_service import hh_service
from bot.utils.logging import get_logger

logger = get_logger(__name__)


async def perform_search(
    query: str,
    per_page: int = 100,
    max_pages: int | None = None,
    search_in_name_only: bool = True,
    area_id: str | None = None,
    filters: dict | None = None,
) -> tuple[dict | None, int]:
    """Perform search and return all results with response time."""
    start_time = time.time()
    all_items: list[dict] = []
    total_found = 0
    page = 0
    pages_count = 0
    max_retries = 3
    retry_delay = 2  # seconds

    # First, perform initial search with all filters for the first page only
    initial_page_results = None
    retries = 0

    while retries < max_retries:
        try:
            min_salary = filters.get("min_salary") if filters else None
            remote_only = filters.get("remote_only") if filters else None
            freshness_days = filters.get("freshness_days") if filters else None
            employment = filters.get("employment") if filters else None
            experience = filters.get("experience") if filters else None

            initial_page_results = await hh_service.search_vacancies(
                query,
                area=area_id,
                page=0,  # Only fetch first page to check if filters are too restrictive
                per_page=per_page,
                search_in_name_only=search_in_name_only,
                min_salary=min_salary,
                remote_only=remote_only,
                freshness_days=freshness_days,
                employment=employment,
                experience=experience,
            )

            if initial_page_results:
                # Check if the initial search with all filters returned no results
                if initial_page_results.get("found", 0) == 0 and filters:
                    logger.info(f"No results found with all filters (total found: 0). Trying less restrictive search for query: {query}")

                    # Try with minimal filters - only area if available
                    initial_page_results = await hh_service.search_vacancies(
                        query,
                        area=area_id,
                        page=0,
                        per_page=per_page,
                        search_in_name_only=search_in_name_only,
                        # Only apply area, skip other restrictive filters
                    )

                    if initial_page_results and initial_page_results.get("found", 0) > 0:
                        logger.info(f"Found {initial_page_results.get('found', 0)} results with less restrictive search")
                    else:
                        logger.info("No results even with less restrictive search")

                break  # Exit retry loop if we have a valid response (either from original or fallback search)

            retries += 1
            if retries < max_retries:
                logger.warning(
                    f"Failed to fetch initial page (attempt {retries}/{max_retries}), retrying..."
                )
                await asyncio.sleep(retry_delay * retries)
        except Exception as e:
            logger.warning(
                f"Exception fetching initial page (attempt {retries + 1}/{max_retries}): {e}"
            )
            retries += 1
            if retries < max_retries:
                await asyncio.sleep(retry_delay * retries)
            else:
                logger.error(
                    f"Failed to fetch initial page after {max_retries} attempts"
                )
                break

    if not initial_page_results:
        logger.warning("Could not fetch initial page, stopping search")
        # Return early with empty results
        response_time = int((time.time() - start_time) * 1000)
        combined_results = {
            "items": [],
            "found": 0,
            "pages": 0,
        }
        logger.info(
            f"Search completed: found 0 total, fetched 0 items in {response_time}ms"
        )
        return combined_results, response_time

    # Now that we have the initial results (with or without filters), continue with pagination
    total_found = initial_page_results.get("found", 0)
    pages_count = initial_page_results.get("pages", 0)

    # Add items from the first page
    all_items.extend(initial_page_results.get("items", []))

    # Continue pagination if there are more pages to fetch
    page = 1
    while True:
        if max_pages and page >= max_pages:
            break

        if pages_count and page >= pages_count:
            break # No more pages to fetch

        # For subsequent pages, use the same filter approach as the first page
        retries = 0
        page_results = None

        while retries < max_retries:
            try:
                min_salary = filters.get("min_salary") if filters else None
                remote_only = filters.get("remote_only") if filters else None
                freshness_days = filters.get("freshness_days") if filters else None
                employment = filters.get("employment") if filters else None
                experience = filters.get("experience") if filters else None

                # Determine which search approach to use for pagination based on the initial results
                # If initial search was done with fallback (no filters) and found results, continue without filters
                initial_search_used_filters = filters and not (initial_page_results.get("found", 0) > 0 and filters and
                    initial_page_results.get("found", 0) == 0)  # This was the original attempt that failed

                # Simpler approach: if the fallback search was used (initial results found after fallback), continue without filters
                # We can determine this by checking if the initial search originally returned 0 results with filters
                original_search_had_filters = bool(filters)
                fallback_may_have_been_used = initial_page_results.get("found", 0) > 0 and original_search_had_filters

                if fallback_may_have_been_used:
                    # Use the same approach as the fallback (no additional filters beyond area)
                    page_results = await hh_service.search_vacancies(
                        query,
                        area=area_id,
                        page=page,
                        per_page=per_page,
                        search_in_name_only=search_in_name_only,
                        # Only apply area, skip other restrictive filters
                    )
                else:
                    # Use the same filters as the initial successful search
                    page_results = await hh_service.search_vacancies(
                        query,
                        area=area_id,
                        page=page,
                        per_page=per_page,
                        search_in_name_only=search_in_name_only,
                        min_salary=min_salary,
                        remote_only=remote_only,
                        freshness_days=freshness_days,
                        employment=employment,
                        experience=experience,
                    )

                if page_results:
                    break
                retries += 1
                if retries < max_retries:
                    logger.warning(
                        f"Failed to fetch page {page} (attempt {retries}/{max_retries}), retrying..."
                    )
                    await asyncio.sleep(retry_delay * retries)
            except Exception as e:
                logger.warning(
                    f"Exception fetching page {page} (attempt {retries + 1}/{max_retries}): {e}"
                )
                retries += 1
                if retries < max_retries:
                    await asyncio.sleep(retry_delay * retries)
                else:
                    logger.error(
                        f"Failed to fetch page {page} after {max_retries} attempts"
                    )
                    break

        if not page_results:
            logger.warning(f"Could not fetch page {page}, stopping pagination")
            break

        items = page_results.get("items", [])
        if not items:
            break

        all_items.extend(items)
        page += 1
        await asyncio.sleep(0.5)

    response_time = int((time.time() - start_time) * 1000)

    combined_results = {
        "items": all_items,
        "found": total_found,
        "pages": pages_count if pages_count else (page + 1),
    }

    logger.info(
        f"Search completed: found {total_found} total, fetched {len(all_items)} items in {response_time}ms"
    )

    return combined_results, response_time
