import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import {
  formatAge,
  formatCurrency,
  formatDuration,
  formatNumber,
  formatPercent,
  MetricBadge,
  prettyKey,
  reasonLabel,
  StatusPill,
} from "@/components/ui";
import { rangeQuery } from "@/lib/api";

describe("console formatters", () => {
  it("formats missing values explicitly instead of inventing numbers", () => {
    expect(formatNumber(null)).toBe("N/A");
    expect(formatCurrency(undefined)).toBe("N/A");
    expect(formatPercent(null)).toBe("N/A");
    expect(formatDuration(null)).toBe("N/A");
    expect(formatAge(undefined)).toBe("—");
  });

  it("formats currency, percentages and age buckets", () => {
    expect(formatCurrency(12.5)).toBe("₹12.5");
    expect(formatPercent(50)).toBe("50%");
    expect(formatNumber(1234)).toBe("1,234");
    expect(formatAge(45)).toBe("45s");
    expect(formatAge(600)).toBe("10m");
    expect(formatAge(7200)).toBe("2.0h");
    expect(formatAge(172800)).toBe("2.0d");
    expect(formatDuration(90)).toBe("2m");
  });

  it("turns reason codes and metric keys into readable labels", () => {
    expect(reasonLabel("CUSTOMER_NOT_REACHABLE")).toBe("Customer Not Reachable");
    expect(prettyKey("tms.write_failed")).toBe("Tms Write Failed");
  });
});

describe("metric status labelling", () => {
  it("renders actual, estimated and unavailable badges distinctly", () => {
    for (const status of ["actual", "estimated", "unavailable"] as const) {
      const markup = renderToStaticMarkup(<MetricBadge status={status} />);
      expect(markup).toContain(`metric-badge metric-${status}`);
      expect(markup).toContain(`>${status}<`);
    }
  });

  it("renders status pills with a normalized class", () => {
    const markup = renderToStaticMarkup(<StatusPill value="needs_human" />);
    expect(markup).toContain("status-pill status-needs-human");
    expect(markup).toContain("needs human");
  });
});

describe("analytics range query", () => {
  it("includes custom dates only for a custom range", () => {
    expect(rangeQuery("7d", "2026-01-01", "2026-01-07")).toBe("range=7d");
    expect(rangeQuery("custom", "2026-01-01", "2026-01-07")).toBe(
      "range=custom&date_from=2026-01-01&date_to=2026-01-07",
    );
  });
});
