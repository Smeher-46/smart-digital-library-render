package com.smartlibrary.app
import com.smartlibrary.app.data.local.FavouriteEntity
import com.smartlibrary.app.data.repository.LibraryRepository
import com.smartlibrary.app.domain.model.*
import com.smartlibrary.app.presentation.viewmodel.HomeViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.*
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Before
import org.junit.Test
@OptIn(ExperimentalCoroutinesApi::class)
class HomeViewModelTest {
    private val dispatcher = StandardTestDispatcher()
    @Before fun setUp() { Dispatchers.setMain(dispatcher) }
    @After fun tearDown() { Dispatchers.resetMain() }
    private class FakeRepository(private val fail: Boolean = false) : LibraryRepository {
        override val isLoggedIn = true; override val isAdmin = false; override val userName = "Test Reader"
        private val sample = listOf(Book(1, "Alpha", "Author A", null, null, null, null, 2020, 2, 2),
            Book(2, "Beta", "Author B", null, null, null, null, 2021, 1, 0))
        override suspend fun books(search: String?, categoryId: Int?, availableOnly: Boolean) =
            if (fail) Result.failure(RuntimeException("Server unavailable")) else Result.success(Outcome(sample))
        override suspend fun notifications() = Result.success(listOf(AppNotification(1, "Hi", "Welcome", false, "2026-12-15")))
        // Unused in this test:
        override suspend fun register(email: String, password: String, fullName: String) = error("unused")
        override suspend fun login(email: String, password: String) = error("unused")
        override fun logout() {}
        override suspend fun me() = error("unused")
        override suspend fun book(id: Int) = error("unused")
        override suspend fun bookByIsbn(isbn: String) = error("unused")
        override suspend fun categories() = error("unused")
        override suspend fun borrow(bookId: Int) = error("unused")
        override suspend fun returnBook(borrowingId: Int) = error("unused")
        override suspend fun myBorrowings() = error("unused")
        override suspend fun borrowingHistory() = error("unused")
        override suspend fun favourites() = error("unused")
        override suspend fun toggleFavourite(book: Book, makeFavourite: Boolean) = error("unused")
        override fun favouriteIds(): Flow<List<FavouriteEntity>> = flowOf(emptyList())
        override suspend fun resources() = error("unused")
        override suspend fun bundles() = error("unused")
        override suspend fun things() = error("unused")
        override suspend fun submitPrinting(documentName: String, pages: Int, copies: Int) = error("unused")
        override suspend fun myPrinting() = error("unused")
        override suspend fun markNotificationRead(id: Int) = error("unused")
        override suspend fun adminStats() = error("unused")
        override suspend fun adminUsers() = error("unused")
        override suspend fun createBook(title: String, author: String, isbn: String?, totalCopies: Int) = error("unused")
        override suspend fun deleteBook(id: Int) = error("unused")
    }
    @Test fun homeLoadsFeaturedRecentAndUnread() = runTest {
        val vm = HomeViewModel(FakeRepository()); advanceUntilIdle()
        assertFalse(vm.state.value.loading)
        assertEquals(listOf("Alpha", "Beta"), vm.state.value.featured.map { it.title })
        assertEquals(listOf("Beta", "Alpha"), vm.state.value.recent.map { it.title })
        assertEquals(1, vm.state.value.unread)
    }
    @Test fun homeSurfacesError() = runTest {
        val vm = HomeViewModel(FakeRepository(fail = true)); advanceUntilIdle()
        assertFalse(vm.state.value.loading)
        assertEquals("Server unavailable", vm.state.value.error)
    }
}
