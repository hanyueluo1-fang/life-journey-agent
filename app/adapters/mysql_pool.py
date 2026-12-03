from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from queue import Empty, LifoQueue
from threading import BoundedSemaphore, Lock
from typing import Iterator, Protocol

import pymysql
from pymysql.connections import Connection

from app.adapters.mysql_collect import connect_collect


class MySQLPool:
    """提供线程安全的 MySQL 连接借用能力。"""

    def __init__(self, *, pool_size: int = 5) -> None:
        if pool_size <= 0:
            raise ValueError("MySQL 连接池大小必须大于 0。")
        self._pool_size = pool_size
        self._permits = BoundedSemaphore(pool_size)
        self._idle_connections: LifoQueue[Connection] = LifoQueue(maxsize=pool_size)
        self._state_lock = Lock()
        self._close_lock = Lock()
        self._closed = False

    @contextmanager
    def borrow(self) -> Iterator[Connection]:
        connection = self._acquire()
        try:
            yield connection
        finally:
            self._return(connection)

    def close(self) -> None:
        """关闭连接池中的连接，并停止提供新的连接。"""
        with self._close_lock:
            if self._closed:
                return
            for _ in range(self._pool_size):
                self._permits.acquire()
            self._closed = True
            try:
                with self._state_lock:
                    while True:
                        try:
                            connection = self._idle_connections.get_nowait()
                        except Empty:
                            break
                        self._close_connection(connection)
            finally:
                for _ in range(self._pool_size):
                    self._permits.release()

    def _acquire(self) -> Connection:
        self._permits.acquire()
        try:
            with self._state_lock:
                if self._closed:
                    raise RuntimeError("MySQL 连接池已关闭。")
                while True:
                    try:
                        connection = self._idle_connections.get_nowait()
                    except Empty:
                        connection = connect_collect()
                    try:
                        connection.ping(reconnect=True)
                    except pymysql.MySQLError:
                        self._close_connection(connection)
                        continue
                    return connection
        except BaseException:
            self._permits.release()
            raise

    def _return(self, connection: Connection) -> None:
        try:
            with self._state_lock:
                if self._closed:
                    self._close_connection(connection)
                    return
                self._idle_connections.put_nowait(connection)
        finally:
            self._permits.release()

    @staticmethod
    def _close_connection(connection: Connection) -> None:
        try:
            connection.close()
        except pymysql.MySQLError:
            pass


class SingleConnectionSource:
    """包装 CLI 使用的单个 MySQL 连接。"""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    @contextmanager
    def borrow(self) -> Iterator[Connection]:
        yield self._connection

    def close(self) -> None:
        """关闭被包装的 MySQL 连接。"""
        self._connection.close()


class ConnectionSource(Protocol):
    """LocalHistory 可用的 MySQL 连接来源。"""

    def borrow(self) -> AbstractContextManager[Connection]:
        ...

    def close(self) -> None:
        ...


