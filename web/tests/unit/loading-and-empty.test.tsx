import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { EmptyState } from "../../src/kit/EmptyState";
import { Loading } from "../../src/kit/Loading";

// Production-ready items 8 (#757) and 12 (#758).
describe("Loading", () => {
  it("shows placeholder rows, hidden from screen readers, and says Loading to them", () => {
    const { container } = render(<Loading query={{ failureCount: 0 }} />);
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading…")).toHaveClass("visually-hidden");
    expect(container.querySelector(".skeleton")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelectorAll(".skeleton-row")).toHaveLength(4);
  });

  it("takes a row count, and works with no query", () => {
    const { container } = render(<Loading rows={2} />);
    expect(container.querySelectorAll(".skeleton-row")).toHaveLength(2);
  });

  it("says it is trying again after a failed read, with no placeholder rows", () => {
    const { container } = render(<Loading query={{ failureCount: 1 }} />);
    expect(screen.getByRole("status")).toHaveTextContent("Having trouble loading. Trying again…");
    expect(container.querySelector(".skeleton")).toBeNull();
  });
});

describe("EmptyState", () => {
  it("shows a title, a hint and the next step as a link", () => {
    render(
      <MemoryRouter>
        <EmptyState title="No customers yet" action={{ to: "/b/b-1/customers/new", label: "Add your first customer" }}>
          Save a buyer once.
        </EmptyState>
      </MemoryRouter>,
    );
    expect(screen.getByText("No customers yet")).toHaveClass("empty-state-title");
    expect(screen.getByText("Save a buyer once.")).toHaveClass("empty-state-hint");
    expect(screen.getByRole("link", { name: "Add your first customer" })).toHaveAttribute("href", "/b/b-1/customers/new");
  });

  it("leaves the button out for a role that can't act", () => {
    render(
      <MemoryRouter>
        <EmptyState title="No products yet" />
      </MemoryRouter>,
    );
    expect(screen.queryByRole("link")).toBeNull();
  });
});
