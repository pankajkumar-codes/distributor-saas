import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { FilePicker } from "../../src/kit/FilePicker";

// #737: the Look C file chooser keeps the browser's own input (named by its label) and shows the chosen name.
describe("FilePicker", () => {
  it("is named by its label, passes the change on and shows the chosen file", () => {
    const onChange = vi.fn();
    render(
      <>
        <label htmlFor="f">Choose a bill</label>
        <FilePicker id="f" accept=".pdf" onChange={onChange} />
      </>,
    );
    const input = screen.getByLabelText("Choose a bill") as HTMLInputElement;
    expect(input).toHaveAttribute("type", "file");
    expect(input).toHaveAttribute("accept", ".pdf");
    expect(screen.getByText("or drop it here")).toBeInTheDocument();
    fireEvent.change(input, { target: { files: [new File(["x"], "bill.pdf", { type: "application/pdf" })] } });
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(screen.getByText("bill.pdf")).toBeInTheDocument();
  });

  it("says how many files were chosen when it takes several, and shows its own button words", () => {
    render(
      <>
        <label htmlFor="g">Invoices</label>
        <FilePicker id="g" multiple button="Add more files" />
      </>,
    );
    expect(screen.getByText("Add more files")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Invoices"), { target: { files: [new File(["a"], "a.pdf"), new File(["b"], "b.pdf")] } });
    expect(screen.getByText("2 files")).toBeInTheDocument();
  });

  it("drops the shown name once the card clears the input after sending (Staff review of #740)", () => {
    const Card = ({ n }: { n: number }) => (
      <>
        <label htmlFor="h">Report</label>
        <FilePicker id="h" data-n={n} />
      </>
    );
    const { rerender } = render(<Card n={0} />);
    const input = screen.getByLabelText("Report") as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "mtr.csv")] } });
    expect(screen.getByText("mtr.csv")).toBeInTheDocument();
    Object.defineProperty(input, "files", { configurable: true, value: [] }); // what input.value = "" does in a browser
    rerender(<Card n={1} />);
    expect(screen.queryByText("mtr.csv")).toBeNull();
    expect(screen.getByText("or drop it here")).toBeInTheDocument();
  });
});
