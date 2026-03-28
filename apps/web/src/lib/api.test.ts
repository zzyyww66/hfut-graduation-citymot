import { describe, expect, test } from "vitest";

import { API_BASE_URL } from "./api";

describe("API base URL", () => {
  test("defaults to the Phase 1 local backend origin", () => {
    expect(API_BASE_URL).toBe("http://localhost:8000/api/v1");
  });
});
