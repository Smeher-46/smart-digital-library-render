package com.smartlibrary.app.data.local
import androidx.room.*
import kotlinx.coroutines.flow.Flow
@Entity(tableName = "cached_books")
data class CachedBookEntity(@PrimaryKey val id: Int, val title: String, val author: String, val isbn: String?,
    val description: String?, val categoryId: Int?, val coverUrl: String?, val publishedYear: Int?,
    val totalCopies: Int, val availableCopies: Int, val cachedAt: Long = System.currentTimeMillis())
@Entity(tableName = "favourites")
data class FavouriteEntity(@PrimaryKey val bookId: Int, val title: String, val author: String, val coverUrl: String?)
@Dao interface LibraryDao {
    @Query("SELECT * FROM cached_books ORDER BY title") fun cachedBooks(): Flow<List<CachedBookEntity>>
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun cacheBooks(books: List<CachedBookEntity>)
    @Query("SELECT * FROM favourites ORDER BY title") fun favourites(): Flow<List<FavouriteEntity>>
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun addFavourite(f: FavouriteEntity)
    @Query("DELETE FROM favourites WHERE bookId = :bookId") suspend fun removeFavourite(bookId: Int)
    @Query("SELECT EXISTS(SELECT 1 FROM favourites WHERE bookId = :bookId)") suspend fun isFavourite(bookId: Int): Boolean
}
@Database(entities = [CachedBookEntity::class, FavouriteEntity::class], version = 1, exportSchema = false)
abstract class LibraryDatabase : RoomDatabase() { abstract fun dao(): LibraryDao }
