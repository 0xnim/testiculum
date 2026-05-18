/**
 * Sample JavaScript tests for testiculum daemon verification.
 */

test('adds 1 + 2 to equal 3', () => {
    expect(1 + 2).toBe(3);
});

test('subtracts 5 - 3 = 2', () => {
    expect(5 - 3).toBe(2);
});

test('string concatenation', () => {
    expect('hello' + ' ' + 'world').toBe('hello world');
});

test('array includes', () => {
    expect([1, 2, 3]).toContain(2);
});

test('object property access', () => {
    const obj = { name: 'test', value: 42 };
    expect(obj.value).toBe(42);
});

test('failing test', () => {
    expect(1).toBe(2);
});
