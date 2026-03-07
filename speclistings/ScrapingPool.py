class ScrapingWorker():
    pass


class ScrapingPool():
    """
    This class implements queue-based multiprocesing or thread (not sure which is appropriate here)

    - We may need to create one queue for each worker, unless they can somehow share the queue
    - Each worker should be pulling events from the queue and scraping them
    - As a future idea Each worker could have an internal heap where we push the items it processes, along with a
      delay indicating how long to wait before putting that event back on the queue
    - For now, we should just add a constant delay for all events before adding them back to the queue
    - I think this wrapper should have a queue, and if we add a LIST of items, we clear the existing queue
        - That way, when we update the events we have Specs for, we can reset the events to avoid just re-putting
          them all on the queue, tho maybe there is a better way, since if a thread is currently processing an event,
          and the queue gets cleared, it would be added back after and we'd have a duplicate
    - Obviously we're going to need a worker class
    - It would be nice if the worker could either save to a database (probably Postgres but maybe Mongo) OR
      write to the .cache directory. If we can only do one for now, the .cache is preferable, but I think in the future
      we want to maintain both options for debugging
    """

    def __init__(self, num_threads=5, wait=0.01, reprocess_delay=60):
        self.num_threads = num_threads


if __name__ == '__main__':
    # for testing purposes, read the latest events discovery pickle and add all the events to the queue
    pass
