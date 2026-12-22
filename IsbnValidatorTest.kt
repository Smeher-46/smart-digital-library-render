package com.smartlibrary.app
import com.smartlibrary.app.domain.IsbnValidator
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
class IsbnValidatorTest {
    @Test fun validIsbn13() { assertTrue(IsbnValidator.isValid("978-0-7432-7356-5")) }
    @Test fun validIsbn10() { assertTrue(IsbnValidator.isValid("0-306-40615-2")) }
    @Test fun invalidChecksum() { assertFalse(IsbnValidator.isValid("9780743273566")) }
    @Test fun invalidLength() { assertFalse(IsbnValidator.isValid("12345")) }
    @Test fun normaliseStripsHyphens() { assertTrue(IsbnValidator.normalise("978-0-7432-7356-5") == "9780743273565") }
}
