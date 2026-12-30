import { getApiErrorMessage, normalizeApiError } from './api';

describe('normalizeApiError (UX-003)', () => {
  test('maps FastAPI 422 detail arrays to field errors', () => {
    const normalized = normalizeApiError({
      response: {
        status: 422,
        data: {
          detail: [
            { loc: ['body', 'piece_mark_no'], msg: 'field required', type: 'missing' },
            { loc: ['body', 'grade'], msg: 'invalid value', type: 'value_error' },
          ],
        },
      },
    });
    expect(normalized.status).toBe(422);
    expect(normalized.fieldErrors).toEqual({
      piece_mark_no: 'field required',
      grade: 'invalid value',
    });
    expect(normalized.message).toBe('Please correct the highlighted fields.');
  });

  test('returns stable safe messages for 403, 404, 409 and 500 without raw stack traces', () => {
    expect(normalizeApiError({ response: { status: 403, data: {} } }).message)
      .toBe('You do not have permission to perform this action.');
    expect(normalizeApiError({ response: { status: 404, data: {} } }).message)
      .toBe('The requested record was not found.');
    const conflict = normalizeApiError({
      response: {
        status: 409,
        data: { detail: { message: 'Modified elsewhere', current_record: { id: 3 } } },
      },
    });
    expect(conflict.message).toBe('Modified elsewhere');
    expect(conflict.currentRecord).toEqual({ id: 3 });

    const server = normalizeApiError({
      response: {
        status: 500,
        data: { detail: 'Traceback (most recent call last): secret-token' },
      },
    });
    expect(server.status).toBe(500);
    expect(server.message).toBe('The server could not complete the request. Please try again.');
    expect(server.message).not.toContain('Traceback');
    expect(server.message).not.toContain('secret-token');
  });

  test('handles network failures and exposes getApiErrorMessage', () => {
    expect(normalizeApiError(new Error('Network Error')).message)
      .toBe('Unable to reach the server. Check your connection and try again.');
    expect(getApiErrorMessage({ response: { status: 403, data: { detail: 'Forbidden project' } } }))
      .toBe('Forbidden project');
    expect(getApiErrorMessage(null, 'Fallback')).toBe('Fallback');
  });
});
