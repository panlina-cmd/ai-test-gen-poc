function filterResponse(input, ignorePaths) {
  function shouldIgnore(key) {
    return ignorePaths.indexOf(key) >= 0;
  }

  function copy(value) {
    if (Array.isArray(value)) {
      return value.map(copy);
    }
    if (value && typeof value === 'object') {
      var result = {};
      Object.keys(value).forEach(function(key) {
        if (!shouldIgnore(key)) {
          result[key] = copy(value[key]);
        }
      });
      return result;
    }
    return value;
  }

  return copy(input);
}
