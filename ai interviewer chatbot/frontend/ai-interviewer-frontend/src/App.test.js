import { render, screen } from "@testing-library/react";
import App from "./App";

test("renders AI Interviewer Pro login screen", () => {
  render(<App />);
  const heading = screen.getByText(/AI Interviewer Pro/i);
  expect(heading).toBeInTheDocument();
});
