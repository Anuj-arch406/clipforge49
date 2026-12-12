/**
 * Browser-oriented component tests (vitest + happy-dom / jsdom).
 * Not claimed complete unless this file is executed successfully.
 */
import { describe, it, expect, afterEach } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/Tabs";
import { Input } from "@/components/ui/Input";
import { useState } from "react";

afterEach(() => cleanup());

describe("M1-3 Button", () => {
  it("renders accessible name from children", () => {
    render(<Button>Save clip</Button>);
    expect(screen.getByRole("button", { name: "Save clip" })).toBeTruthy();
  });

  it("is keyboard focusable", async () => {
    const user = userEvent.setup();
    render(<Button>Focus me</Button>);
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Focus me" }));
  });
});

describe("M1-3 Dialog", () => {
  function Harness() {
    const [open, setOpen] = useState(true);
    return (
      <Dialog open={open} onClose={() => setOpen(false)} title="Confirm export">
        <p>Export this clip?</p>
        <Button onClick={() => setOpen(false)}>Close</Button>
      </Dialog>
    );
  }

  it("exposes dialog role and title", () => {
    render(<Harness />);
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByText("Confirm export")).toBeTruthy();
  });

  it("closes on Escape", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByRole("dialog")).toBeTruthy();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("M1-3 Tabs", () => {
  it("switches panels and sets aria-selected", async () => {
    const user = userEvent.setup();
    render(
      <Tabs defaultValue="a">
        <TabsList>
          <TabsTrigger value="a">Alpha</TabsTrigger>
          <TabsTrigger value="b">Beta</TabsTrigger>
        </TabsList>
        <TabsContent value="a">Panel A</TabsContent>
        <TabsContent value="b">Panel B</TabsContent>
      </Tabs>,
    );
    expect(screen.getByText("Panel A")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Alpha" }).getAttribute("aria-selected")).toBe("true");
    await user.click(screen.getByRole("tab", { name: "Beta" }));
    expect(screen.getByText("Panel B")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Beta" }).getAttribute("aria-selected")).toBe("true");
  });
});

describe("M1-3 Input", () => {
  it("associates label and supports keyboard", async () => {
    const user = userEvent.setup();
    render(<Input label="Project title" />);
    const input = screen.getByLabelText("Project title");
    await user.type(input, "My podcast");
    expect((input as HTMLInputElement).value).toBe("My podcast");
  });
});
