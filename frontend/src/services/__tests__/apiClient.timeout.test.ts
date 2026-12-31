/**
 * Unit tests for ApiClient timeout configuration
 *
 * Testing: P0-1 - Fix UI Display Issue - REST API Timeout Too Short
 * Issue: #541
 *
 * Tests verify that the API client has sufficient timeout for long-running
 * RAG queries (57+ seconds).
 *
 * Note: ApiClient is a singleton, so we test the axios.create configuration.
 */

// Mock axios.create to capture configuration
const mockAxiosInstance = {
  post: jest.fn(),
  get: jest.fn(),
  put: jest.fn(),
  delete: jest.fn(),
  interceptors: {
    request: { use: jest.fn() },
    response: { use: jest.fn() },
  },
};

let capturedConfig: any = null;

jest.mock('axios', () => {
  const mockCreate = jest.fn((config) => {
    capturedConfig = config; // Capture the config
    return mockAxiosInstance;
  });

  return {
    __esModule: true,
    default: {
      create: mockCreate,
    },
    create: mockCreate,
  };
});

describe('ApiClient Timeout Configuration', () => {
  beforeAll(() => {
    // Import ApiClient to trigger singleton creation
    require('../apiClient');
  });

  describe('Default timeout configuration', () => {
    it('should have timeout set to 300 seconds (300000ms) for long-running queries', () => {
      // Assert - Check captured configuration
      expect(capturedConfig).toBeDefined();
      expect(capturedConfig.timeout).toBe(300000); // 5 minutes — matches nginx /api proxy
    });

    it('should not have the old 30-second or 120-second timeouts', () => {
      expect(capturedConfig.timeout).not.toBe(30000);
      expect(capturedConfig.timeout).not.toBe(120000);
    });

    it('should allow queries that take well over 2 minutes (observed 78s–147s cuts)', () => {
      expect(capturedConfig.timeout).toBeGreaterThanOrEqual(300000);
      expect(capturedConfig.timeout).toBe(300000);
    });
  });

  describe('Configuration rationale', () => {
    it('should support queries taking longer than the old 120-second timeout', () => {
      expect(capturedConfig.timeout).toBeGreaterThan(120000);
    });

    it('should provide a ~5 minute upper bound matching nginx /api', () => {
      expect(capturedConfig.timeout).toBe(300000);
    });
  });
});
